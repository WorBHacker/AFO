"""Approvals from the phone (stage 5, D21, Q14): the user's own Telegram bot.

The hub talks to the Bot API only when the user has put their bot's token into the Windows Credential Manager
(`python -m hub key set telegram_bot_token`), and only with the one chat they linked: `python -m hub telegram link`
prints a one-time code, valid 10 minutes, and "/link <code>" sent to the bot from the user's chat binds it. The bot
answers nobody else.

What goes to the phone (Telegram is a cloud service, D21): for a project that allows the cloud, the request with its
command or diff; for any other, a short notice without code ("an agent waits for an answer in «proj»: file edit").
"Разрешить" / "Отклонить" answer from the phone; a destructive command is not answered from the phone at all - only
in the app. The message is updated when the request is answered anywhere (or expires). Finished agent runs are
reported too. Long polling (getUpdates); network trouble is waited out - the log names its kind, and the same trouble
in a row is one line with its count (23.1).

Telegram takes a message of 4096 characters at most (counted in UTF-16 units, once its marks are read) and refuses a
longer one whole. What we show is cut to that by characters, «полностью — в окне AFO» said; a message refused as too
long all the same goes again short, with its buttons (ВО64): a request that did not reach the phone is an agent
waiting for an answer nobody was asked.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import html
import json
import logging
import secrets
import sqlite3
import time
from typing import Any

import httpx

from common.i18n import N_, tr

from .approvals import ApprovalError, ApprovalQueue
from .db import Database, utc_now
from .events import EventBus
from .secrets import SecretStore

log = logging.getLogger("hub.telegram")

TOKEN = "telegram_bot_token"
API = "https://api.telegram.org"
CHAT_KEY = "telegram.chat_id"
LINK_KEY = "telegram.link"
HELD_KEY = "telegram.held"  # what waits for the morning, or for the next try (N3: it outlives a restart)
# a request's id -> the message that asks about it («доделки» П16: it outlives a restart, so a request the stopped
# hub let go loses its buttons on the phone)
MESSAGES_KEY = "telegram.messages"
LINK_TTL_S = 600
POLL_S = 25  # getUpdates long poll
IDLE_S = 30.0  # without a token: look again this often
BACKOFF_S = (2, 5, 15, 60)
PREVIEW_LINES = 30
LIMIT = 4096  # Telegram's: a message's text, in UTF-16 units, once its marks are read
SPARE = 16  # of the limit, left unused: line ends and the like, which we may count not as Telegram does
DECIDED = {"allowed": N_("✅ Разрешено"), "denied": N_("⛔ Отклонено"), "expired": N_("⌛ Не дождался ответа")}
GOAL_WORDS = {"achieved": N_("🎯 Цель достигнута"), "blocked": N_("✋ Цель ждёт вас (решение — в окне AFO)"),
              "budget": N_("⏳ Цель дошла до предела (продолжить можно в окне)")}  # fmt: skip
GOAL_LIMIT = N_("⏸ Цель на паузе: лимит подписки Claude Code (продолжить — в окне, когда он сбросится)")


# --- linking a chat ---


def _setting(conn: sqlite3.Connection, key: str) -> Any:
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return json.loads(row["value"]) if row else None


def _set(conn: sqlite3.Connection, key: str, value: Any) -> None:
    conn.execute(
        "INSERT INTO settings (key, value, updated_at) VALUES (?, ?, ?) ON CONFLICT (key) DO UPDATE SET"
        " value = excluded.value, updated_at = excluded.updated_at",
        (key, json.dumps(value), utc_now()),
    )


def new_link_code(conn: sqlite3.Connection) -> str:
    """A one-time code for "/link <code>"; only its hash is kept."""
    code = f"{secrets.randbelow(10**6):06d}"
    _set(conn, LINK_KEY, {"hash": hashlib.sha256(code.encode()).hexdigest(), "until": time.time() + LINK_TTL_S})
    return code


def linked_chat(conn: sqlite3.Connection) -> int | None:
    return _setting(conn, CHAT_KEY)


def try_link(conn: sqlite3.Connection, chat_id: int, code: str) -> bool:
    pending = _setting(conn, LINK_KEY)
    if not pending or time.time() > pending["until"]:
        return False
    if hashlib.sha256(code.strip().encode()).hexdigest() != pending["hash"]:
        return False
    _set(conn, CHAT_KEY, chat_id)
    conn.execute("DELETE FROM settings WHERE key = ?", (LINK_KEY,))
    return True


def unlink(conn: sqlite3.Connection) -> None:
    """The chat unlinked - and (problem 156, Ф2) the requests' messages in it forgotten: a chat linked later had them
    edited in it at the answer. The running bot forgets its own copy when it hears `telegram.unlinked`."""
    conn.execute("DELETE FROM settings WHERE key IN (?, ?, ?)", (CHAT_KEY, LINK_KEY, MESSAGES_KEY))


# --- what goes to the phone ---


def units(text: str) -> int:
    """A text's length as Telegram counts it: in UTF-16 units - a smiley is two."""
    return len(text) + sum(ord(ch) > 0xFFFF for ch in text)


def fitted(text: str, room: int) -> str:
    """`text` whole when it takes `room` units or fewer; else its beginning that does - by whole characters - with
    «… полностью — в окне AFO» in the same room."""
    if units(text) <= room:
        return text
    more = "\n" + tr("… полностью — в окне AFO")
    left, kept = room - units(more), []
    for ch in text:
        left -= 2 if ord(ch) > 0xFFFF else 1
        if left < 0:
            break
        kept.append(ch)
    return "".join(kept).rstrip() + more


def too_long(exc: BaseException) -> bool:
    """Telegram's refusal of a message longer than it takes («Bad Request: message is too long»)."""
    said = str(exc).casefold()
    return "too long" in said or "too_long" in said


def request_text(approval: dict[str, Any], project: dict[str, Any] | None, *, short: bool = False) -> str:
    """The message for a request (HTML): with the command or diff for a cloud-allowed project, a notice otherwise -
    and when asked for the `short` one. What is shown is cut to the lines a phone shows well, and by characters to
    what Telegram takes (ВО64: 30 lines of any length were a message it refused)."""
    who = "Claude Code" if approval.get("client") == "hub-claude-code" else tr("Агент")
    what = {"command": tr("команда"), "write": tr("правка файла"), "network": tr("запрос в сеть")}.get(
        approval["kind"], tr("действие"))  # fmt: skip
    where = tr(" в «{project}»", project=html.escape(project["name"])) if project else ""
    head = tr("<b>{who} ждёт ответа</b>{where}: {what} ({tool})", who=who, where=where, what=what,
              tool=html.escape(approval["tool"]))  # fmt: skip
    if approval.get("destructive"):
        head += "\n" + tr("⚠️ Разрушительное действие — ответить можно только в приложении.")
    if approval.get("unsaved"):  # D47
        head += "\n" + tr("⚠️ Файл открыт в редакторе AFO с несохранёнными правками.")
    if short or not project or not project.get("cloud_ok"):  # D21: a local-only project's code stays out of the cloud
        return head + "\n" + tr("Подробности — в приложении AFO.")
    preview = approval.get("preview") or {}
    lines = str(preview.get("text") or "").splitlines()
    more = "\n" + tr("… ещё {count} строк", count=len(lines) - PREVIEW_LINES) if len(lines) > PREVIEW_LINES else ""
    shown = fitted("\n".join(lines[:PREVIEW_LINES]) + more, LIMIT - units(head) - SPARE)
    return f"{head}\n<pre>{html.escape(shown)}</pre>" if shown else head


def buttons(approval: dict[str, Any]) -> dict[str, Any] | None:
    if approval.get("destructive"):
        return None
    return {"inline_keyboard": [[{"text": tr("Разрешить"), "callback_data": f"ok:{approval['id']}"},
                                 {"text": tr("Отклонить"), "callback_data": f"no:{approval['id']}"}]]}  # fmt: skip


class Refused(httpx.HTTPError):
    """Telegram's own refusal - its answer «ok: false» -, `code` its error_code: a 429 (too many requests) or a 5xx
    passes, another (a bad request, the bot blocked) is the same at any try."""

    def __init__(self, message: str, code: Any) -> None:
        super().__init__(message)
        self.code = code if isinstance(code, int) else 0

    @property
    def lasting(self) -> bool:
        return self.code != 429 and self.code < 500


ANSWERED = ("approval.decided", "run.answered")  # a request or a question answered: a held one of it is not sent


def _answers(event: Any, held: tuple[str, dict[str, Any]]) -> bool:
    """Whether `event` answers the held request (approval.decided) or the agent's question (run.answered)."""
    kind, payload = held
    if event.type == "approval.decided":
        gone = (event.payload.get("approval") or {}).get("id")
        return gone is not None and (payload.get("approval") or {}).get("id") == gone
    return kind == "run.question" and payload.get("id") is not None and payload.get("id") == event.payload.get("id")


def why(exc: BaseException) -> str:
    """What went wrong, for the log: the kind of error and its text - a dropped connection has no text (23.1)."""
    text = str(exc).strip()
    return f"{type(exc).__name__}: {text}" if text else type(exc).__name__


def _repeated(trouble: str, times: int) -> None:
    if times:
        log.warning("telegram: %s - %s more times in a row", trouble, times)


def _open(conn: sqlite3.Connection, approval_id: Any) -> bool:
    """Whether the request still waits for an answer: one answered, or let go by a hub that stopped, does not."""
    found = conn.execute("SELECT status FROM approvals WHERE id = ?", (approval_id,)).fetchone()
    return found is not None and found["status"] == "pending"


def _ended(conn: sqlite3.Connection, approval_id: Any) -> dict[str, Any] | None:
    """How a request ended, as `approval.decided` tells it: {status, decided_by, comment}; None while it is asked. One
    gone from the database ended for good: «не дождался»."""
    found = conn.execute("SELECT status, decided_by, comment FROM approvals WHERE id = ?", (approval_id,)).fetchone()
    if found is None:
        return {"status": "expired", "decided_by": "hub", "comment": None}
    return None if found["status"] == "pending" else dict(found)


def _asked(conn: sqlite3.Connection, question_id: Any) -> bool:
    """(«доделки» П17) Whether the agent's question still waits for an answer: one answered, or let go with its run or
    the hub's stop ('expired' - nothing is said of that), does not."""
    found = conn.execute("SELECT status FROM run_questions WHERE id = ?", (question_id,)).fetchone()
    return found is not None and found["status"] == "pending"


def _project(conn: sqlite3.Connection, project_id: str | None) -> dict[str, Any] | None:
    found = project_id and conn.execute("SELECT name, cloud_ok FROM projects WHERE id = ?", (project_id,)).fetchone()
    return {"name": found["name"], "cloud_ok": bool(found["cloud_ok"])} if found else None


class TelegramBot:
    def __init__(self, db: Database, bus: EventBus, approvals: ApprovalQueue, store: SecretStore,
                 http: httpx.AsyncClient | None = None, api: str = API, quiet=None):  # fmt: skip
        self._db = db
        self._bus = bus
        self._approvals = approvals
        self._store = store
        self._http = http
        self._api = api
        self._tasks: list[asyncio.Task] = []
        self._messages: dict[str, int] = {}  # approval id -> the message that asks about it (MESSAGES_KEY)
        self._messages_read = False  # the map as the database has it read into `_messages`
        self._tidied = False  # the messages of requests let go before this start shown so (П16)
        self._offset = 0
        self._quiet = quiet  # the quiet hours now: their end, or None (9.7, Q23)
        self._held: list[tuple[str, dict[str, Any]]] = []  # what waits for the morning
        self._kept: str | None = None  # the held list as the database has it (HELD_KEY); None - not read yet
        self._trouble = ""  # why the night's list did not go through last time (said once)

    def start(self) -> None:
        self._tasks = [asyncio.create_task(self._poll()), asyncio.create_task(self._follow())]

    async def stop(self) -> None:
        for task in self._tasks:
            task.cancel()
        for task in self._tasks:
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task

    # --- the Bot API ---

    async def _call(self, method: str, **params: Any) -> Any:
        token = self._store.get(TOKEN)
        if not token:
            raise LookupError("no bot token")
        http = self._http or httpx.AsyncClient(timeout=POLL_S + 10)
        try:
            response = await http.post(f"{self._api}/bot{token}/{method}", json=params, timeout=POLL_S + 10)
        finally:
            if self._http is None:
                await http.aclose()
        body = response.json()
        if not body.get("ok"):
            raise Refused(f"{method}: {body.get('description', response.status_code)}",
                          body.get("error_code") or response.status_code)  # fmt: skip
        return body["result"]

    async def me(self) -> dict[str, Any]:
        """The bot itself (getMe): a check of the token. LookupError without one."""
        return await self._call("getMe")

    # --- incoming: /link, button presses ---

    async def _poll(self) -> None:
        trouble, last, repeats = 0, "", 0  # the same trouble in a row is one line, its count when it ends (23.1)
        while True:
            await asyncio.sleep(0)  # a poll that answers at once must not hold the loop
            try:
                if not self._store.get(TOKEN):
                    await asyncio.sleep(IDLE_S)
                    continue
                updates = await self._call("getUpdates", offset=self._offset, timeout=POLL_S,
                                           allowed_updates=["message", "callback_query"])  # fmt: skip
                trouble = 0
            except Exception as exc:  # the network's trouble, an answer that is no JSON - and the secret storage's:
                # the token was read outside this `try`, and one error of the Credential Manager ended the poll
                # without a word, till the hub's restart
                wait = BACKOFF_S[min(trouble, len(BACKOFF_S) - 1)]
                trouble += 1
                if why(exc) == last:
                    repeats += 1
                else:
                    _repeated(last, repeats)
                    last, repeats = why(exc), 0
                    log.warning("telegram: %s; again in %s s", last, wait)
                await asyncio.sleep(wait)
                continue
            _repeated(last, repeats)
            last, repeats = "", 0
            for update in updates:
                self._offset = max(self._offset, update["update_id"] + 1)
                try:
                    await self._handle(update)
                except Exception:
                    log.exception("telegram update %s failed", update.get("update_id"))

    async def _handle(self, update: dict[str, Any]) -> None:
        chat = await self._db.acall(linked_chat)
        if "message" in update:
            message = update["message"]
            chat_id, text = message["chat"]["id"], str(message.get("text") or "")
            code = text.removeprefix("/link ") if text.startswith("/link ") else None
            if code is not None and await self._db.acall(lambda conn: try_link(conn, chat_id, code)):
                await self._call("sendMessage", chat_id=chat_id,
                                 text=tr("Готово: этот чат получает запросы подтверждения AFO."))  # fmt: skip
                await self._bus.publish("telegram.linked", {"chat_id": chat_id})
            if chat is not None and chat_id == chat and text and not text.startswith("/"):  # the user's own word
                await self._bus.publish("telegram.message", {"text": text[:2000]})  # schedules wait for it (9.7)
            return  # nothing else is answered: the bot talks to its user only
        query = update.get("callback_query")
        if not query:
            return
        from_chat = (query.get("message") or {}).get("chat", {}).get("id")
        if chat is None or from_chat != chat:
            return
        verb, _, approval_id = str(query.get("data") or "").partition(":")
        note = tr("Готово")
        try:
            if verb in ("ok", "no"):
                await self._approvals.decide(approval_id, allow=verb == "ok", by="telegram")
        except ApprovalError:
            note = tr("На этот запрос уже ответили")
        await self._call("answerCallbackQuery", callback_query_id=query["id"], text=note)

    # --- outgoing: requests, answers, finished runs ---

    async def _follow(self) -> None:
        subscription = self._bus.subscribe(("approval.requested", "approval.decided", "run.finished",
                                            "run.question", "run.answered", "run.notice", "goal.status",
                                            "telegram.unlinked"))  # fmt: skip
        first = True  # («доделки» П16) the first look at once, not after a minute: what the stopped hub let go is shown
        while True:
            try:
                event = None if first else await asyncio.wait_for(subscription.queue.get(), 60)
            except TimeoutError:
                event = None
            first = False
            try:
                if event is not None and event.type == "telegram.unlinked":  # not held for the morning: no message
                    await self._forget()
                    continue
                if await self._hold(event):
                    continue
                if event is not None:
                    try:
                        await self._send(event.type, event.payload)
                    except httpx.HTTPError as exc:  # (ВО112) by day too: a passing trouble - the network, a 429 or a
                        if isinstance(exc, Refused) and exc.lasting:  # 5xx - does not lose it: it joins the held
                            raise  # list, for the next event or minute; one Telegram refuses for good is dropped
                        self._wait(event, event.type, exc, held="")
                        await self._keep()
            except (httpx.HTTPError, ValueError, LookupError) as exc:
                log.warning("telegram: %s not sent: %s", getattr(event, "type", "the night's"), why(exc))
            except Exception:
                log.exception("telegram: %s failed", getattr(event, "type", "the night's"))

    async def _hold(self, event: Any) -> bool:
        """In the quiet hours requests and the agent's words wait for the morning (Q23); then they go, in order -
        a request or a question answered in the window meanwhile is not sent at all. True when this event waits.

        Each held one leaves the list only once sent (the settings' audit, Н37: the list was taken out before sending,
        and the first network error lost all of it): on a network error the rest - and this event behind them - wait
        for the next event or minute; one Telegram itself refuses is dropped, it would be refused at any try.

        The list is kept in the database (N3: in memory only, a restart at night lost it): read at the first look,
        written at each change. A held request nobody waits for an answer to any more - answered, or let go by a hub
        that stopped - is dropped when its turn comes."""
        if self._kept is None:
            stored = await self._db.acall(lambda conn: _setting(conn, HELD_KEY)) or []
            self._held = [(kind, payload) for kind, payload in stored] + self._held
            self._kept = json.dumps(stored)
        if not self._tidied:
            await self._tidy()
        held = await self._holding(event)
        await self._keep()
        return held

    async def _keep(self) -> None:
        """The held list into the database, when it changed since it was written."""
        now = json.dumps(self._held)
        if now == self._kept:
            return

        def write(conn: sqlite3.Connection) -> None:
            conn.execute(
                "INSERT INTO settings (key, value, updated_at) VALUES (?, ?, ?) ON CONFLICT (key) DO UPDATE SET"
                " value = excluded.value, updated_at = excluded.updated_at",
                (HELD_KEY, now, utc_now()),
            )

        await self._db.acall(write)
        self._kept = now

    async def _asking(self) -> dict[str, int]:
        """The requests' messages (П16): the database's map read once, beside those sent since."""
        if not self._messages_read:
            stored = await self._db.acall(lambda conn: _setting(conn, MESSAGES_KEY)) or {}
            self._messages = {**stored, **self._messages}
            self._messages_read = True
        return self._messages

    async def _keep_messages(self) -> None:
        await self._asking()
        kept = dict(self._messages)
        await self._db.acall(lambda conn: _set(conn, MESSAGES_KEY, kept))

    async def _forget(self) -> None:
        """(Problem 156, Ф2) The chat was unlinked: the requests' messages were in it - none of them is edited in a
        chat linked later. The database's map goes again: this bot may have written it after `unlink` took it."""
        self._messages, self._messages_read = {}, True
        await self._db.acall(lambda conn: conn.execute("DELETE FROM settings WHERE key = ?", (MESSAGES_KEY,)))

    async def _tidy(self) -> None:
        """(«доделки» П16) The requests whose messages were sent before this start and that nobody waits for now - let
        go at the hub's stop, answered while the bot was away: each message loses its buttons and says how it ended,
        as `approval.decided` does, and is forgotten. A trouble that passes leaves the rest for the next look; it is
        not raised - the event of this look would be lost with it."""
        if not await self._asking():
            self._tidied = True
            return
        chat = await self._db.acall(linked_chat)
        if chat is None or not self._store.get(TOKEN):
            return
        for approval_id, message_id in list(self._messages.items()):
            ended = await self._db.acall(lambda conn, i=approval_id: _ended(conn, i))
            if ended is None:
                continue  # still asked: its answer will be shown under it
            try:
                await self._decided(chat, message_id, ended)
            except Refused as exc:
                if not exc.lasting:
                    log.warning("telegram: a let go request's message not edited, again later: %s", why(exc))
                    return
                log.warning("telegram: a let go request's message not edited, forgotten: %s", why(exc))
            except (httpx.HTTPError, ValueError, LookupError) as exc:
                log.warning("telegram: a let go request's message not edited, again later: %s", why(exc))
                return
            self._messages.pop(approval_id, None)
            await self._keep_messages()
        self._tidied = True

    async def _decided(self, chat: int, message_id: int, approval: dict[str, Any]) -> None:
        """The message that asked about a request, once it ended: its buttons taken away, how it ended said under it -
        and where it was answered. (Problem 156, Ф1) One the hub let go itself, unanswered - its run ended, the hub
        stopped - names no place: it said «(в приложении)», as if somebody answered it there."""
        by = {"telegram": tr(" (с телефона)"), "hub": ""}.get(approval.get("decided_by") or "", tr(" (в приложении)"))
        status = approval.get("status", "")
        said = (tr(DECIDED[status]) if status in DECIDED else status) + by
        short = said
        if approval.get("comment") and status == "denied":
            said += f": {html.escape(fitted(str(approval['comment']), LIMIT - units(said) - SPARE))}"
        await self._call("editMessageReplyMarkup", chat_id=chat, message_id=message_id,
                         reply_markup={"inline_keyboard": []})  # fmt: skip
        await self._say(chat, said, short, reply_parameters={"message_id": message_id})

    async def _holding(self, event: Any) -> bool:
        quiet = await self._quiet() if self._quiet is not None else None
        if event is not None and event.type in ANSWERED:
            kept = [h for h in self._held if not _answers(event, h)]
            answered_held = len(kept) != len(self._held)
            self._held = kept
            if answered_held or event.type == "run.answered":
                return True  # its request never went out: nothing to edit; an answered question: nothing to say
        if quiet is not None:
            if event is None or event.type == "approval.decided":
                return event is None  # a request sent before the night: its message shows the answer
            self._held.append((event.type, event.payload))
            return True
        while self._held:
            kind, payload = self._held[0]
            asked, question = (payload.get("approval") or {}).get("id"), payload.get("id")
            if kind == "approval.requested" and not await self._db.acall(lambda conn, i=asked: _open(conn, i)):
                self._held.pop(0)  # answered, or let go by a hub that stopped: nobody waits for its answer (N3)
                await self._keep()
                continue
            if kind == "run.question" and not await self._db.acall(lambda conn, i=question: _asked(conn, i)):
                self._held.pop(0)  # (П17) its run ended, or the hub's stop let it go: nobody waits for its answer
                await self._keep()
                continue
            try:
                await self._send(kind, payload)
            except Refused as exc:
                if not exc.lasting:
                    return self._wait(event, kind, exc)
                log.warning("telegram: Telegram refused the night's %s, dropped: %s", kind, exc)
            except (httpx.HTTPError, ValueError, LookupError) as exc:  # the network, an answer that is no JSON
                return self._wait(event, kind, exc)
            self._held.pop(0)
            await self._keep()  # sent: a restart now does not send it again
        self._trouble = ""
        return False

    def _wait(self, event: Any, kind: str, exc: BaseException, held: str = "the night's ") -> bool:
        """The held list not sent through - the night's, or a message by day (ВО112): it waits, this event behind it;
        the same trouble is said once."""
        if event is not None:
            self._held.append((event.type, event.payload))
        if why(exc) != self._trouble:
            self._trouble = why(exc)
            log.warning("telegram: %s%s not sent, %s wait for the next try: %s", held, kind, len(self._held),
                        self._trouble)  # fmt: skip
        return True

    async def _say(self, chat: int, text: str, short: str, **extra: Any) -> Any:
        """sendMessage (HTML). A message Telegram refuses as too long - it counts what is seen, and we may count
        otherwise - goes again as `short`, with the same buttons (ВО64)."""
        try:
            return await self._call("sendMessage", chat_id=chat, text=text, parse_mode="HTML", **extra)
        except httpx.HTTPError as exc:
            if not too_long(exc) or short == text:
                raise
            log.warning("telegram: a message of %s characters was too long for it, sent short", len(text))
            return await self._call("sendMessage", chat_id=chat, text=short, parse_mode="HTML", **extra)

    async def _send(self, kind: str, payload: dict[str, Any]) -> None:
        chat = await self._db.acall(linked_chat)
        if chat is None or not self._store.get(TOKEN):
            return
        details = tr("Подробности — в приложении AFO.")
        if kind in ("run.question", "run.notice"):  # the autonomous agent asks, or says (9.4): answered in the window
            head = tr("Агент спрашивает (ответ — в окне AFO)") if kind == "run.question" else tr("Агент сообщает")
            said = fitted(str(payload.get("question") or payload.get("text") or ""), LIMIT - units(head) - SPARE)
            await self._say(chat, f"<b>{head}</b>\n{html.escape(said)}", f"<b>{head}</b>\n{details}")
            return
        if kind == "goal.status":  # a chat's goal met, or waiting for the human (D44): what to do is in the window
            status = payload.get("status") or ""
            head = tr(GOAL_WORDS[status]) if status in GOAL_WORDS else None
            if status == "paused" and payload.get("subscription") is not None:  # Claude Code's limit (20.3)
                head = tr(GOAL_LIMIT)
            if head and not payload.get("proving"):  # a run of the proving ground (D45): not the person's goal
                goal = payload.get("goal") or {}
                room = (LIMIT - units(head) - SPARE) // 2  # the goal's words and what became of it: a half each
                text = (f"<b>{head}</b>\n{html.escape(fitted(str(goal.get('objective') or ''), room))}\n"
                        f"<i>{html.escape(fitted(str(payload.get('detail') or ''), room))}</i>")  # fmt: skip
                await self._say(chat, text, f"<b>{head}</b>\n{details}")
            return
        if kind == "run.finished":
            run = payload.get("run") or {}
            words = {"done": tr("готово"), "error": tr("ошибка"), "cancelled": tr("отменён")}
            name = fitted(str(run.get("profile_name") or ""), 200)  # a profile's name has no limit (ВО112, «Мельче»)
            text = tr("Агент «{name}»: {status}", name=html.escape(name),
                      status=words.get(run.get("status"), run.get("status")))  # fmt: skip
            await self._call("sendMessage", chat_id=chat, text=text, parse_mode="HTML")
            return
        approval = payload.get("approval") or {}
        if kind == "approval.requested" and approval.get("status") == "pending":
            project = await self._db.acall(lambda conn: _project(conn, approval.get("project_id")))
            extra = {"reply_markup": buttons(approval)} if buttons(approval) else {}
            sent = await self._say(chat, request_text(approval, project),
                                   request_text(approval, project, short=True), **extra)  # fmt: skip
            await self._asking()
            self._messages[approval["id"]] = sent["message_id"]
            await self._keep_messages()  # (П16) a restart before its answer still finds its message
        elif kind == "approval.decided" and approval.get("id") in await self._asking():
            message_id = self._messages.pop(approval["id"])
            await self._keep_messages()
            await self._decided(chat, message_id, approval)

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

(69.1) Taken once: the number of the last update taken is kept in the settings (`telegram.offset`) - a restart reads on
from it, and Telegram does not hand out again what the hub took before it stopped (a schedule ran twice). A message
older than STALE_S - it came while AFO was off, or could not be reached - is not done: it is kept and counted, and the
bot asks «Пока AFO был выключен, пришло сообщений: N. Выполнить?» (В5 of stage 69). Messages are worked on one after
another in their own task, the poll does not wait for them; a button press is answered at once, in a task of its own.
A subscription the bus gave up on (its queue full) is taken anew, and the requests waiting meanwhile are looked up.

(69.2) Its owner only: a private chat alone is linked (a group's every member would be heard), and its owner - the one
who sent «/link» - is kept (`telegram.owner`); a message or a button press from anyone else is not heard. A group linked
before is not honoured. A code takes five wrong tries; the sixth ends it. An unlinking the bus does not carry (the
command line's runs apart from the hub) is seen by the bot itself: the chat it wrote to is gone.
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
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx

from common.i18n import N_, tr

from . import dictation, ffmpeg, privacy
from . import telegram_media as media
from .approvals import ApprovalError, ApprovalQueue
from .db import Database, utc_now
from .events import EventBus
from .secrets import SecretStore
from .sound import SoundError
from .telegram_chat import TelegramChat, for_schedule
from .telegram_commands import MENU, command_of, from_telegram, report_of

log = logging.getLogger("hub.telegram")

TOKEN = "telegram_bot_token"
API = "https://api.telegram.org"
CHAT_KEY = "telegram.chat_id"
OWNER_KEY = "telegram.owner"  # (69.2) the person who linked the chat: only they are heard
LINK_KEY = "telegram.link"
LINK_TRIES = 5  # (69.2) wrong codes a link code takes; the next one ends it
HELD_KEY = "telegram.held"  # what waits for the morning, or for the next try (N3: it outlives a restart)
# a request's id -> the message that asks about it («доделки» П16: it outlives a restart, so a request the stopped
# hub let go loses its buttons on the phone)
MESSAGES_KEY = "telegram.messages"
QUESTIONS_KEY = "telegram.questions"  # (69.5) an agent's question's message -> its id: a reply to it answers it
OFFSET_KEY = "telegram.offset"  # (69.1) the next update to take: a restart reads on from it
STALE_KEY = "telegram.stale"  # (69.1) messages that came while AFO was off: done only when the person says so
STALE_S = 300  # a message older than this when it is taken was not sent to an AFO that was there to hear it
STALE_MOST = 50  # of such messages, the last ones kept
STALE_ASK = N_("Пока AFO был выключен, пришло сообщений: {count}. Выполнить?")
WAKE_S = 60.0  # the follower looks at the night's list and at its subscription this often, with no event
FOLLOWED = (
    "approval.requested",
    "approval.decided",
    "run.finished",
    "run.question",
    "run.answered",
    "run.notice",
    "goal.status",
    "telegram.unlinked",
    "batch.finished",
)  # fmt: skip - (79.7) a batch's end
LINK_TTL_S = 600
POLL_S = 25  # getUpdates long poll
FILE_S = 300  # (69.6) a file of 50 MB on a slow line
RETRY_MOST_S = 30.0  # a 429's wait, at most: a longer one ends in the window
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
    """The linked chat - a private one: Telegram numbers groups and channels below zero, and a group linked before
    69.2 is not honoured (each of its members was heard)."""
    chat = _setting(conn, CHAT_KEY)
    return chat if isinstance(chat, int) and chat > 0 else None


def owner(conn: sqlite3.Connection) -> int | None:
    """(69.2) Who is heard: the person who linked the chat - in a chat linked before 69.2, its own number (a private
    chat's number is its person's)."""
    return _setting(conn, OWNER_KEY) or linked_chat(conn)


def try_link(conn: sqlite3.Connection, chat_id: int, code: str, *, private: bool = True,
             person: int | None = None) -> bool:  # fmt: skip
    """«/link <code>»: the chat linked when the code is right and still valid - a private chat alone (69.2), its
    person kept as the owner. A wrong code counts: the sixth wrong one ends the code."""
    pending = _setting(conn, LINK_KEY)
    if not pending or time.time() > pending["until"]:
        return False
    if hashlib.sha256(code.strip().encode()).hexdigest() != pending["hash"]:
        tries = int(pending.get("tries") or 0) + 1
        if tries > LINK_TRIES:
            conn.execute("DELETE FROM settings WHERE key = ?", (LINK_KEY,))
            log.warning("telegram: %s wrong link codes - the code is ended (a new one: python -m hub telegram link)",
                        tries)  # fmt: skip
        else:
            _set(conn, LINK_KEY, {**pending, "tries": tries})
        return False
    if not private:
        return False  # a group or a channel: each of its members would be heard (69.2)
    _set(conn, CHAT_KEY, chat_id)
    _set(conn, OWNER_KEY, person if person is not None else chat_id)
    conn.execute("DELETE FROM settings WHERE key = ?", (LINK_KEY,))
    return True


def unlink(conn: sqlite3.Connection) -> None:
    """The chat unlinked - and (problem 156, Ф2) the requests' messages in it forgotten: a chat linked later had them
    edited in it at the answer. The running bot forgets its own copy when it hears `telegram.unlinked` - or sees the
    chat gone (69.2: the command line's unlinking is not on the hub's bus)."""
    conn.execute("DELETE FROM settings WHERE key IN (?, ?, ?, ?, ?)",
                 (CHAT_KEY, OWNER_KEY, LINK_KEY, MESSAGES_KEY, STALE_KEY))  # fmt: skip


def stash(conn: sqlite3.Connection, message: dict[str, Any]) -> int:
    """(69.1) A message that came while AFO was off, kept to be done when the person says so; how many wait now."""
    kept = [*(_setting(conn, STALE_KEY) or []), message][-STALE_MOST:]
    _set(conn, STALE_KEY, kept)
    return len(kept)


def take_stale(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    """(69.1) The messages that waited, taken out: «Выполнить» does them, «Пропустить» lets them go."""
    kept = _setting(conn, STALE_KEY) or []
    conn.execute("DELETE FROM settings WHERE key = ?", (STALE_KEY,))
    return kept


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
    own_plan = approval.get("tool") == "set_plan" and not approval.get("project_id")  # (69.5) a task of no project:
    # its plan is the person's own goal in steps - shown, «Разрешить» needs it
    if short or (not own_plan and (not project or not project.get("cloud_ok"))):  # D21: a local-only project's code
        return head + "\n" + tr("Подробности — в приложении AFO.")  # stays out of the cloud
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

    def __init__(self, message: str, code: Any, retry_after: Any = None) -> None:
        super().__init__(message)
        self.code = code if isinstance(code, int) else 0
        self.retry_after = float(retry_after) if isinstance(retry_after, int | float) else 0.0  # a 429's wait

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
                 http: httpx.AsyncClient | None = None, api: str = API, quiet=None, commands: Any = None,
                 chat: Any = None):  # fmt: skip
        self._commands = commands  # (69.3) hub/telegram_commands.py's: /status, /stop, /tasks, /help
        self._menu_set = False  # (69.3) the commands' menu told to Telegram once a poll went through
        # (69.4) the person's words - a question in the chat «Telegram» (hub/telegram_chat.py)
        files = {"send_file": self._send_file, "fetch": self._fetch, "hear": self._hear}  # (69.6, 69.7)
        self._asking_chat = None if chat is None else TelegramChat(db, bus, chat, self._plain, self._typing, **files)
        self.sound: Any = None  # (69.7) set by the server: the recogniser that hears a voice message
        self.files: Path | None = None  # (73.7) set by the server: data/files, where a task's made files are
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
        # (69.1) the person's messages, worked on one after another apart from the poll: (message, done though old)
        self._inbox: asyncio.Queue[tuple[dict[str, Any], bool]] = asyncio.Queue()
        self._pressed: set[asyncio.Task] = set()  # button presses being answered, each in a task of its own
        self._stale_new = False  # messages that came while AFO was off were kept: the person is asked about them
        self._subscription: Any = None  # the follower's on the bus (69.1: taken anew when the bus gives up on it)
        self._chat_seen: int | None = None  # (69.2) the chat the requests' messages went to: gone - they are forgotten

    def start(self) -> None:
        self._tasks = [asyncio.create_task(self._poll()), asyncio.create_task(self._follow()),
                       asyncio.create_task(self._work())]  # fmt: skip

    async def stop(self) -> None:
        for task in [*self._tasks, *self._pressed]:
            task.cancel()
        for task in [*self._tasks, *self._pressed]:
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task
        if self._asking_chat is not None:
            await self._asking_chat.stop()

    async def _plain(self, text: str) -> None:
        """(69.4) A message of plain text to the linked chat - an answer, as the model wrote it. Telegram's «too many
        requests» (about one message a second in a chat - risk 5 of stage 69) is waited out as it says, once."""
        chat = await self._db.acall(linked_chat)
        if chat is None:
            return
        try:
            await self._call("sendMessage", chat_id=chat, text=text)
        except Refused as exc:
            if exc.code != 429:
                raise
            await asyncio.sleep(min(exc.retry_after or 1.0, RETRY_MOST_S))
            await self._call("sendMessage", chat_id=chat, text=text)

    async def _typing(self) -> None:
        """(69.4) «печатает…» in the linked chat while an answer is written."""
        chat = await self._db.acall(linked_chat)
        if chat is not None:
            await self._call("sendChatAction", chat_id=chat, action="typing")

    async def _fetch(self, item: dict[str, Any]) -> bytes:
        """(69.7) A file of the person's message, taken from Telegram; ValueError - the words why not (bigger than
        Telegram gives a bot)."""
        if int(item.get("size") or 0) > media.TAKEN_MOST:
            raise ValueError(tr(media.TOO_BIG_IN))
        found = await self._call("getFile", file_id=item["file_id"])
        if not isinstance(found, dict) or not found.get("file_path"):
            raise ValueError(tr(media.TOO_BIG_IN))
        http = self._http or httpx.AsyncClient(timeout=FILE_S)
        try:
            response = await http.get(f"{self._api}/file/bot{self._store.get(TOKEN)}/{found['file_path']}",
                                      timeout=FILE_S)  # fmt: skip
            response.raise_for_status()
        finally:
            if self._http is None:
                await http.aclose()
        if len(response.content) > media.TAKEN_MOST:
            raise ValueError(tr(media.TOO_BIG_IN))
        return response.content

    async def _hear(self, data: bytes, seconds: float) -> str:
        """(69.7) A voice message heard on this computer: its OGG made a WAV of 16 kHz by ffmpeg, then heard by the
        dictation's recogniser (68.2) in the person's language, with their own words (68.6). Nothing of it is kept.
        ValueError - the words why not."""
        sound = self.sound
        program = ffmpeg.find(sound.tools) if sound is not None else None
        if program is None:
            raise ValueError(tr("Голосовое не распознано: нет ffmpeg — его ставит мастер первого запуска"))
        folder = sound.models / "audio" / ".heard"  # beside the models, as the dictation's own recordings
        folder.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=folder) as work:
            voice, wav = Path(work) / "voice.ogg", Path(work) / "voice.wav"
            voice.write_bytes(data)
            try:
                await asyncio.to_thread(ffmpeg.voice_track, program, voice, wav, seconds=(seconds or 120) + 0.3,
                                        rate=16000, channels=1)  # fmt: skip
            except Exception as exc:  # a file ffmpeg does not read
                raise ValueError(tr("Голосовое не распознано: {why}", why=str(exc))) from None
            heard = wav.read_bytes()
        kept = await self._db.acall(dictation.saved)
        try:
            said = await sound.transcribe(heard, asyncio.Event(), kept["language"], kept["words"])
        except SoundError as exc:
            raise ValueError(str(exc)) from None
        return str(said.get("text") or "")

    async def _send_file(self, item: dict[str, Any]) -> str:
        """(69.6) A picture, a video or a file to the linked chat: "" - sent; else the words why not (too big for
        Telegram, gone, refused)."""
        chat = await self._db.acall(linked_chat)
        if chat is None:
            return ""
        sent, why_not = media.fits(item)
        if sent is None:
            return why_not
        method, field = media.FIELDS[sent["kind"]]
        data = await asyncio.to_thread(sent["path"].read_bytes)
        try:
            await self._call(method, files={field: (sent["name"], data)}, chat_id=chat)
        except (httpx.HTTPError, ValueError) as exc:
            log.warning("telegram: %s not sent: %s", sent["name"], why(exc))
            return tr("Файл «{name}» не ушёл в Telegram — он в окне AFO", name=sent["name"])
        return ""

    # --- the Bot API ---

    async def _call(self, method: str, files: dict[str, tuple[str, bytes]] | None = None, **params: Any) -> Any:
        """A Bot API method; `files` - a file sent in parts (69.6: sendPhoto, sendVideo, sendDocument), the other
        fields beside it as form fields."""
        token = self._store.get(TOKEN)
        if not token:
            raise LookupError("no bot token")
        http = self._http or httpx.AsyncClient(timeout=POLL_S + 10)
        url = f"{self._api}/bot{token}/{method}"
        try:
            if files:
                form = {k: json.dumps(v) if isinstance(v, dict | list) else str(v) for k, v in params.items()}
                response = await http.post(url, data=form, files=files, timeout=FILE_S)
            else:
                response = await http.post(url, json=params, timeout=POLL_S + 10)
        finally:
            if self._http is None:
                await http.aclose()
        body = response.json()
        if not body.get("ok"):
            raise Refused(f"{method}: {body.get('description', response.status_code)}",
                          body.get("error_code") or response.status_code,
                          (body.get("parameters") or {}).get("retry_after"))  # fmt: skip
        return body["result"]

    async def me(self) -> dict[str, Any]:
        """The bot itself (getMe): a check of the token. LookupError without one."""
        return await self._call("getMe")

    # --- incoming: /link, button presses ---

    async def _poll(self) -> None:
        trouble, last, repeats = 0, "", 0  # the same trouble in a row is one line, its count when it ends (23.1)
        try:  # (69.1) where the hub stopped: what was taken before it is not handed out again
            self._offset = max(self._offset, int(await self._db.acall(lambda conn: _setting(conn, OFFSET_KEY)) or 0))
        except Exception as exc:
            log.warning("telegram: the last update taken is not read, from Telegram's own: %s", why(exc))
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
                said = why(exc)
                if isinstance(exc, Refused) and exc.code == 409:  # (69.1) another AFO polls the same bot: it takes
                    said = "the bot is polled by another copy of AFO (409)"  # the messages, and this one sees none
                if said == last:
                    repeats += 1
                else:
                    _repeated(last, repeats)
                    last, repeats = said, 0
                    log.warning("telegram: %s; again in %s s", last, wait)
                await asyncio.sleep(wait)
                continue
            _repeated(last, repeats)
            last, repeats = "", 0
            if not self._menu_set and self._commands is not None:  # (69.3) «/» on the phone shows the commands
                self._menu_set = True
                try:
                    menu = [{"command": name, "description": tr(said)} for name, said in MENU]
                    await self._call("setMyCommands", commands=menu)
                except (httpx.HTTPError, ValueError, LookupError) as exc:
                    log.warning("telegram: the commands' menu not set: %s", why(exc))
            if not updates:
                continue
            for update in updates:
                self._offset = max(self._offset, update["update_id"] + 1)
            try:  # taken: kept before it is done - a restart does not do it a second time (69.1)
                await self._db.acall(lambda conn, taken=self._offset: _set(conn, OFFSET_KEY, taken))
            except Exception as exc:
                log.warning("telegram: the last update taken is not kept: %s", why(exc))
            for update in updates:
                if "callback_query" in update:  # answered at once - a long message's work does not hold it
                    self._spawn(self._press(update["callback_query"]))
                elif "message" in update:
                    self._inbox.put_nowait((update["message"], False))

    def _spawn(self, work: Any) -> None:
        async def quietly() -> None:
            try:
                await work
            except Exception:
                log.exception("telegram: a button press failed")

        task = asyncio.create_task(quietly())
        self._pressed.add(task)
        task.add_done_callback(self._pressed.discard)

    async def _work(self) -> None:
        """(69.1) The person's messages, one after another in the order they came; then the question about those that
        came while AFO was off, if some were kept."""
        while True:
            message, old_ok = await self._inbox.get()
            try:
                await self._message(message, old_ok=old_ok)
            except Exception:
                log.exception("telegram: a message failed")
            if self._inbox.empty() and self._stale_new:
                self._stale_new = False
                try:
                    await self._ask_stale()
                except (httpx.HTTPError, ValueError, LookupError) as exc:
                    log.warning("telegram: the question about the messages that waited is not sent: %s", why(exc))

    async def _handle(self, update: dict[str, Any]) -> None:
        """One update, worked on here and now (the poll hands them on: `_work`, `_spawn`)."""
        if "message" in update:
            await self._message(update["message"])
        elif update.get("callback_query"):
            await self._press(update["callback_query"])

    async def _message(self, message: dict[str, Any], *, old_ok: bool = False) -> None:
        """A message: «/link <code>» from anyone; from the linked chat its words go to the schedules (9.7) - or, sent
        while AFO was off, wait for the person's word (69.1). Nothing else is answered: the bot talks to its user."""
        chat, who = await self._db.acall(lambda conn: (linked_chat(conn), owner(conn)))
        chat_id, text = message["chat"]["id"], str(message.get("text") or "")
        person = (message.get("from") or {}).get("id")
        code = text.removeprefix("/link ") if text.startswith("/link ") else None
        private = (message["chat"].get("type") or ("private" if chat_id > 0 else "group")) == "private"
        if code is not None and await self._db.acall(lambda conn: try_link(conn, chat_id, code, private=private,
                                                                             person=person)):  # fmt: skip
            if chat is not None and chat != chat_id:  # another chat linked: the requests' messages were in the old one
                await self._forget()
            self._chat_seen = chat_id
            await self._call("sendMessage", chat_id=chat_id,
                             text=tr("Готово: этот чат получает запросы подтверждения AFO."))  # fmt: skip
            await self._bus.publish("telegram.linked", {"chat_id": chat_id})
            return
        if chat is None or chat_id != chat or person != who:
            return  # (69.2) its owner alone, in its own chat
        incoming = media.incoming(message)
        if not text and not incoming:
            return
        old = not old_ok and time.time() - float(message.get("date") or time.time()) > STALE_S
        forwarded = any(message.get(key) for key in ("forward_origin", "forward_from", "forward_sender_name"))
        if incoming:  # (69.7) a document, a photo, a voice message: a question to the chat «Telegram»
            if old:
                await self._db.acall(lambda conn: stash(conn, message))
                self._stale_new = True
            elif self._asking_chat is not None:
                await self._asking_chat.ask(str(message.get("caption") or ""), forwarded=forwarded, incoming=incoming)
            return
        replied = message.get("reply_to_message") or {}
        asked = (await self._db.acall(lambda conn: _setting(conn, QUESTIONS_KEY)) or {}).get(
            str(replied.get("message_id")))  # fmt: skip
        if asked and self._commands is not None and not text.startswith("/"):  # (69.5) a reply to an agent's
            if not old:  # question: its answer, in the person's words
                note = await self._commands.answer_question(asked, text)
                under = {"reply_parameters": {"message_id": message["message_id"]}} if "message_id" in message else {}
                await self._call("sendMessage", chat_id=chat, text=note, **under)
            return
        name, rest = command_of(text) if self._commands is not None else ("", "")
        if name:  # (69.3) answered at once, by night too: the person asked; an old command is not done at all
            if not old:
                quoted = str(replied.get("text") or "") if name == "do" else ""  # (69.5) a forwarded message the
                reply, keys = await self._commands.answer(name, rest, quoted=quoted)  # «/do» answered: data
                await self._say(chat, reply, reply, **({"reply_markup": keys} if keys else {}))
            return
        if text.startswith("/"):
            return
        if old:
            await self._db.acall(lambda conn: stash(conn, message))
            self._stale_new = True
            return
        await self._bus.publish("telegram.message", {"text": text[:2000]})  # schedules wait for it (9.7)
        if self._asking_chat is not None and not await self._db.acall(lambda conn: for_schedule(conn, text)):
            await self._asking_chat.ask(text, forwarded=forwarded)  # (69.4) a question in the chat «Telegram»

    async def _ask_stale(self) -> None:
        """(69.1) «Пока AFO был выключен, пришло сообщений: N. Выполнить?» - with «Выполнить» and «Пропустить»."""
        chat = await self._db.acall(linked_chat)
        count = len(await self._db.acall(lambda conn: _setting(conn, STALE_KEY)) or [])
        if chat is None or not count:
            return
        keys = [[{"text": tr("Выполнить"), "callback_data": "old:run"},
                 {"text": tr("Пропустить"), "callback_data": "old:skip"}]]  # fmt: skip
        await self._call("sendMessage", chat_id=chat, text=tr(STALE_ASK, count=count),
                         reply_markup={"inline_keyboard": keys})  # fmt: skip

    async def _press(self, query: dict[str, Any]) -> None:
        """A button pressed in the linked chat: a request answered, or (69.1) the messages that waited - done or let
        go."""
        chat, who = await self._db.acall(lambda conn: (linked_chat(conn), owner(conn)))
        asked_in = query.get("message") or {}
        if chat is None or asked_in.get("chat", {}).get("id") != chat or (query.get("from") or {}).get("id") != who:
            return  # (69.2) pressed by its owner alone
        verb, _, approval_id = str(query.get("data") or "").partition(":")
        note = tr("Готово")
        if verb == "old":
            waited = await self._db.acall(take_stale)
            if approval_id == "run":
                for message in waited:
                    self._inbox.put_nowait((message, True))
                note = tr("Выполняю: {count}", count=len(waited)) if waited else tr("Уже нечего выполнять")
            else:
                note = tr("Пропущено")
            if asked_in.get("message_id") is not None:  # its buttons are spent
                await self._call("editMessageReplyMarkup", chat_id=chat, message_id=asked_in["message_id"],
                                 reply_markup={"inline_keyboard": []})  # fmt: skip
        elif verb in ("stop", "run") and self._commands is not None:  # (69.3) a command's answer's buttons
            note = await self._commands.press(verb, approval_id)
        elif verb == "ans" and self._commands is not None:  # (69.5) an agent's question: an offered answer
            question_id, _, number = approval_id.partition(":")
            note = await self._commands.answer_question(question_id, int(number) if number.isdigit() else -1)
            if asked_in.get("message_id") is not None and note == tr("Ответ передан агенту"):  # its buttons are spent
                await self._call("editMessageReplyMarkup", chat_id=chat, message_id=asked_in["message_id"],
                                 reply_markup={"inline_keyboard": []})  # fmt: skip
        else:
            try:
                if verb in ("ok", "no"):
                    await self._approvals.decide(approval_id, allow=verb == "ok", by="telegram")
            except ApprovalError:
                note = tr("На этот запрос уже ответили")
        await self._call("answerCallbackQuery", callback_query_id=query["id"], text=note)

    # --- outgoing: requests, answers, finished runs ---

    async def _follow(self) -> None:
        self._subscription = self._bus.subscribe(FOLLOWED)
        first = True  # («доделки» П16) the first look at once, not after a minute: what the stopped hub let go is shown
        while True:
            if self._subscription.overflowed and self._subscription.queue.empty():  # (69.1) its queue was full: the
                # bus dropped every event after it, and would drop all to come - what it still held is done, then
                log.warning("telegram: the bus gave up on the bot's subscription; a new one, the requests looked up")
                self._bus.unsubscribe(self._subscription)
                self._subscription = self._bus.subscribe(FOLLOWED)
                try:
                    await self._catch_up()
                except Exception as exc:
                    log.warning("telegram: the waiting requests not looked up: %s", why(exc))
            try:
                event = None if first else await asyncio.wait_for(self._subscription.queue.get(), WAKE_S)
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

    async def _catch_up(self) -> None:
        """(69.1) After a subscription the bus gave up on: each request still waiting whose message never went to the
        phone goes now - held for the morning in the quiet hours, as one heard on the bus."""
        asked = await self._asking()
        for approval in await self._approvals.pending():
            if approval["id"] in asked:
                continue
            missed = SimpleNamespace(type="approval.requested", payload={"approval": approval})
            if not await self._hold(missed):
                await self._send(missed.type, missed.payload)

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

    async def _direct(self, event: Any) -> bool:
        """(69.5) Whether the event is of a task the person set from the phone - its plan, its question, its end: the
        answer to what they did now, not held for the morning."""
        if event is None:
            return False
        payload = event.payload or {}
        run_id = ((payload.get("approval") or {}).get("conversation_id") or payload.get("run_id")
                  or (payload.get("run") or {}).get("id"))  # fmt: skip
        return bool(run_id) and await self._db.acall(lambda conn: from_telegram(conn, run_id))

    async def _holding(self, event: Any) -> bool:
        quiet = await self._quiet() if self._quiet is not None else None
        if quiet is not None and await self._direct(event):
            quiet = None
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
        if chat != self._chat_seen:  # (69.2) unlinked, or another chat linked, where the bus did not say it
            if self._chat_seen is not None:
                await self._forget()
            self._chat_seen = chat
        if chat is None or not self._store.get(TOKEN):
            return
        details = tr("Подробности — в приложении AFO.")
        about = (payload.get("run_id") or payload.get("conversation_id") or (payload.get("run") or {}).get("id")
                 or (payload.get("approval") or {}).get("conversation_id"))  # fmt: skip
        shown = await self._db.acall(lambda conn: privacy.outward(conn, about))  # (69.8) words to the phone, or not
        if kind in ("run.question", "run.notice") and not shown:  # (69.8) a closed project's, or notices only
            head = tr("Агент спрашивает — ответьте в окне AFO") if kind == "run.question" else tr(
                "Агент сообщает — подробности в окне AFO")  # fmt: skip
            await self._call("sendMessage", chat_id=chat, text=f"<b>{head}</b>", parse_mode="HTML")
            return
        if kind in ("run.question", "run.notice"):  # the autonomous agent asks, or says (9.4)
            asks = kind == "run.question" and self._commands is not None  # (69.5) answered from the phone too
            head = tr("Агент спрашивает (ответ — в окне AFO)") if kind == "run.question" else tr("Агент сообщает")
            if asks:
                head = tr("Агент спрашивает — ответьте кнопкой или ответом на это сообщение")
            said = fitted(str(payload.get("question") or payload.get("text") or ""), LIMIT - units(head) - SPARE)
            offered = [str(o.get("label") if isinstance(o, dict) else o) for o in payload.get("options") or []]
            offered = offered[:10] if asks else []
            rows = [[{"text": fitted(option, 60), "callback_data": f"ans:{payload.get('id')}:{n}"}]
                    for n, option in enumerate(offered)]  # fmt: skip
            keys = {"reply_markup": {"inline_keyboard": rows}} if rows else {}
            sent = await self._say(chat, f"<b>{head}</b>\n{html.escape(said)}", f"<b>{head}</b>\n{details}", **keys)
            if asks and payload.get("id") and isinstance(sent, dict):  # a reply to this message answers the question
                message_id, question = str(sent.get("message_id")), str(payload["id"])

                def keep(conn: sqlite3.Connection) -> None:
                    kept = _setting(conn, QUESTIONS_KEY) or {}
                    kept[message_id] = question
                    _set(conn, QUESTIONS_KEY, dict(list(kept.items())[-50:]))

                await self._db.acall(keep)
            return
        if kind == "goal.status":  # a chat's goal met, or waiting for the human (D44): what to do is in the window
            status = payload.get("status") or ""
            head = tr(GOAL_WORDS[status]) if status in GOAL_WORDS else None
            if status == "paused" and payload.get("subscription") is not None:  # Claude Code's limit (20.3)
                head = tr(GOAL_LIMIT)
            if head and not payload.get("proving") and not shown:  # (69.8) a closed project's, or notices only
                await self._call("sendMessage", chat_id=chat, text=f"<b>{head}</b>\n{details}", parse_mode="HTML")
            elif head and not payload.get("proving"):  # a run of the proving ground (D45): not the person's goal
                goal = payload.get("goal") or {}
                room = (LIMIT - units(head) - SPARE) // 2  # the goal's words and what became of it: a half each
                text = (f"<b>{head}</b>\n{html.escape(fitted(str(goal.get('objective') or ''), room))}\n"
                        f"<i>{html.escape(fitted(str(payload.get('detail') or ''), room))}</i>")  # fmt: skip
                await self._say(chat, text, f"<b>{head}</b>\n{details}")
            return
        if kind == "batch.finished":  # (79.7) a batch's end - in the morning when it ended at night: held as any
            found = payload.get("batch") or {}
            text = tr("Пачка «{name}»: сделано {done} из {total}, не вышло {failed}.", name=html.escape(fitted(
                str(found.get("name") or ""), 200)), done=found.get("done", 0), total=found.get("total", 0),
                failed=found.get("failed", 0))  # fmt: skip
            where = tr("Таблица: {path}", path=html.escape(str(payload.get("table") or ""))) if payload.get("table") \
                else ""  # fmt: skip
            await self._call("sendMessage", chat_id=chat, text=f"<b>{text}</b>\n{where}".strip(), parse_mode="HTML")
            return
        if kind == "run.finished":
            run = payload.get("run") or {}
            words = {"done": tr("готово"), "error": tr("ошибка"), "cancelled": tr("отменён")}
            name = fitted(str(run.get("profile_name") or ""), 200)  # a profile's name has no limit (ВО112, «Мельче»)
            text = tr("Агент «{name}»: {status}", name=html.escape(name),
                      status=words.get(run.get("status"), run.get("status")))  # fmt: skip
            report = report_of(run) if run.get("id") and await self._db.acall(
                lambda conn: from_telegram(conn, run["id"])) else ""  # fmt: skip
            if report and not shown:  # (69.8) notices only: the report stays in the window
                await self._call("sendMessage", chat_id=chat, text=f"<b>{text}</b>\n" + tr("Отчёт — в окне AFO"),
                                 parse_mode="HTML")  # fmt: skip
                return
            if report:  # (69.5) a task begun from the phone: its report, not «готово» alone
                full = f"<b>{text}</b>\n{html.escape(fitted(report, LIMIT - units(text) - SPARE - 7))}"
                await self._say(chat, full, f"<b>{text}</b>\n{details}")
                files, left = media.of_report(run.get("report"), self.files, str(run.get("id") or ""))  # 69.6, 73.7
                for item in files:
                    if why_not := await self._send_file(item):
                        await self._call("sendMessage", chat_id=chat, text=why_not)
                if left:
                    await self._call("sendMessage", chat_id=chat, text=fitted(
                        tr("Файлы отчёта — в окне AFO: {names}", names=", ".join(left)), LIMIT - SPARE))  # fmt: skip
                return
            await self._call("sendMessage", chat_id=chat, text=text, parse_mode="HTML")
            return
        approval = payload.get("approval") or {}
        if kind == "approval.requested" and approval.get("status") == "pending":
            project = await self._db.acall(lambda conn: _project(conn, approval.get("project_id")))
            extra = {"reply_markup": buttons(approval)} if buttons(approval) else {}
            full = request_text(approval, project, short=not shown)  # (69.8) a closed project's chat or task: short
            sent = await self._say(chat, full, request_text(approval, project, short=True), **extra)
            await self._asking()
            self._messages[approval["id"]] = sent["message_id"]
            await self._keep_messages()  # (П16) a restart before its answer still finds its message
        elif kind == "approval.decided" and approval.get("id") in await self._asking():
            message_id = self._messages.pop(approval["id"])
            await self._keep_messages()
            await self._decided(chat, message_id, approval)

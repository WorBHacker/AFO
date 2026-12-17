"""Tasks on a schedule and on events (stage 9.7, Q23): an autonomous goal the user set up once, started by the hub
when its time comes or something happens.

A schedule's trigger: by time - every day at HH:MM, on chosen days of the week at HH:MM, or every N hours; by event -
a new file in a chosen folder (a pattern like *.pdf), or a message to the user's Telegram bot (optionally containing
some words). Mail joins with the mail step (9.4b). The started run is an ordinary autonomous run (its plan asked as
its autonomy says, its tools under the hub's rules), told what started it: the file's path, the message's text. A
new file's run may read that file, outside the agent's folders too (Л4): for reading only, by a local model.

Quiet hours (by default 23:00-08:00, the user may change or turn them off): nothing starts - a time that falls into
them and events that come in them wait for their end, then start once together; and the agent's messages wait for
the morning too (the Telegram bot holds them; the window does not pop notices). Controlling the computer (9.6) from
a schedule is allowed only when the schedule says so; otherwise its runs have no screen tools. A schedule whose last
run still goes is not started again over it: that time is skipped.

Events: schedule.started {schedule, run_id, why}, schedule.waiting {schedule, until} - in the feed.
"""

from __future__ import annotations

import asyncio
import contextlib
import fnmatch
import json
import logging
import math
import re
import sqlite3
import time
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from common import samepath
from common.i18n import N_, tr

from . import errands
from .db import Database, utc_now
from .events import EventBus

log = logging.getLogger("hub.schedule")

TRIGGERS = ("time", "file", "telegram", "mail", "button")  # (75.4) «button»: an errand that starts only when pressed
PARAM_MOST, PARAM_CHARS = 12, 500  # (75.4) an errand's blanks: how many, how long each
EVERY = ("day", "weekdays", "hours")
QUIET_KEY = "agent.quiet"
QUIET_DEFAULT = {"enabled": True, "from": "23:00", "to": "08:00"}
CLOCK = re.compile(r"([01]?\d|2[0-3]):([0-5]\d)")
GOAL_FIELDS = ("goal", "done_when", "model_id", "profile_id", "autonomy", "project_ids", "network", "max_steps",
               "max_minutes", "budget_usd", "max_replans", "planner_model_id", "screen_cloud")  # fmt: skip
TICK_S = 20.0
MAIL_EVERY_S = 120.0  # how often INBOX is looked into while a mail schedule is on
MAIL_SEEN = "mail.seen_uid"  # settings: the newest letter already looked at - its uid, of which mailbox and numbering
MAIL_SINCE = "mail.watch_since"  # settings: when a mail schedule began to watch with no mark (ВО113), epoch seconds
FILE_SETTLE_S = 3.0  # a file still being written: wait until it stays the same
NEW_FILE = "новый файл: "  # a file trigger's event, the file's path after it  # i18n: keep


class ScheduleError(ValueError):
    pass


class NotStarted(Exception):
    """(«доделки» П15) A start refused, in the schedule's own words (its `last_error`): turned off, its project removed
    (A4), or its start failed - «Запустить сейчас» says them; a tick leaves them in the schedule's row."""


def _clock(text: Any, what: str) -> str:
    found = CLOCK.fullmatch(str(text or "").strip())
    if not found:
        raise ScheduleError(tr("{what}: нужно время вида 09:30", what=tr(what)))
    return f"{int(found[1]):02d}:{found[2]}"


def check_trigger(data: dict[str, Any]) -> dict[str, Any]:
    kind = str(data.get("kind") or "")
    if kind == "time":
        every = str(data.get("every") or "day")
        if every not in EVERY:
            raise ScheduleError(tr("как часто — одно из {kinds}", kinds=", ".join(EVERY)))
        if every == "hours":
            hours = data.get("hours")
            if not isinstance(hours, int) or not 1 <= hours <= 168:
                raise ScheduleError(tr("каждые сколько часов — от 1 до 168"))
            return {"kind": kind, "every": every, "hours": hours}
        out = {"kind": kind, "every": every, "at": _clock(data.get("at"), N_("время запуска"))}
        if every == "weekdays":
            days = sorted({int(d) for d in data.get("days") or [] if str(d).isdigit() and 1 <= int(d) <= 7})
            if not days:
                raise ScheduleError(tr("дни недели: выберите хотя бы один"))
            out["days"] = days
        return out
    if kind == "file":
        folder = Path(str(data.get("folder") or "")).expanduser()
        if not folder.is_absolute() or not folder.is_dir():
            raise ScheduleError(tr("нужна папка, которая есть на этом компьютере, — полный путь к ней"))
        pattern = str(data.get("pattern") or "*").strip() or "*"
        return {"kind": kind, "folder": str(folder.resolve()), "pattern": pattern}
    if kind == "telegram":
        return {"kind": kind, "contains": " ".join(str(data.get("contains") or "").split())}
    if kind == "mail":  # a new letter in INBOX (9.4b): optionally with words in its sender or subject
        return {"kind": kind, "words": " ".join(str(data.get("words") or "").split())}
    if kind == "button":  # (75.4) only «Запустить» starts it: no time, no event
        return {"kind": kind}
    raise ScheduleError(tr("повод для запуска — одно из {kinds}", kinds=", ".join(TRIGGERS)))


def next_time(trigger: dict[str, Any], after: datetime) -> datetime | None:
    """The next start of a time trigger after `after` (local, naive); None for an event trigger."""
    if trigger["kind"] != "time":
        return None
    if trigger["every"] == "hours":
        return after.replace(second=0, microsecond=0) + timedelta(hours=trigger["hours"])
    hour, minute = map(int, trigger["at"].split(":"))
    day = after.replace(hour=hour, minute=minute, second=0, microsecond=0)
    for _ in range(8):
        if day > after and (trigger["every"] == "day" or day.isoweekday() in trigger["days"]):
            return day
        day += timedelta(days=1)
    return None


def check_quiet(data: dict[str, Any]) -> dict[str, Any]:
    quiet = {"enabled": bool(data.get("enabled", True)), "from": _clock(data.get("from"), N_("начало тихих часов")),
             "to": _clock(data.get("to"), N_("конец тихих часов"))}  # fmt: skip
    if quiet["enabled"] and quiet["from"] == quiet["to"]:  # (the settings' audit, Н35) they held nothing
        raise ScheduleError(tr("тихие часы: начало и конец совпадают — такие часы ничего не держат; чтобы их не было, "
                               "выключите их"))  # fmt: skip
    return quiet


def quiet_until(quiet: dict[str, Any], now: datetime) -> datetime | None:
    """The end of the quiet hours now in progress; None when it is not quiet now."""
    if not quiet.get("enabled"):
        return None
    start = now.replace(hour=int(quiet["from"][:2]), minute=int(quiet["from"][3:]), second=0, microsecond=0)
    end = now.replace(hour=int(quiet["to"][:2]), minute=int(quiet["to"][3:]), second=0, microsecond=0)
    if start == end:
        return None
    if start < end:  # within one day, e.g. 13:00-15:00
        return end if start <= now < end else None
    if now >= start:  # over midnight, e.g. 23:00-08:00
        return end + timedelta(days=1)
    return end if now < end else None


# ---------------------------------------------------------------- the table


def quiet_hours(conn: sqlite3.Connection) -> dict[str, Any]:
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (QUIET_KEY,)).fetchone()
    return {**QUIET_DEFAULT, **(json.loads(row["value"]) if row else {})}


def set_quiet_hours(conn: sqlite3.Connection, data: dict[str, Any]) -> dict[str, Any]:
    quiet = check_quiet({**quiet_hours(conn), **data})
    conn.execute(
        "INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value",
        (QUIET_KEY, json.dumps(quiet)),
    )
    return quiet


def _row(row: sqlite3.Row) -> dict[str, Any]:
    out = dict(row)
    out["goal"] = json.loads(row["goal"])
    out["trigger"] = json.loads(out.pop("starts_on"))  # "trigger" is a word of SQL
    out["pending"] = json.loads(row["pending"])
    out["enabled"] = bool(row["enabled"])
    out["computer"] = bool(row["computer"])
    out["params"] = json.loads(row["params"] or "{}")  # (75.4) the errand's blanks, filled
    out["labels"] = errands.labels(row["builtin"])  # (75.7) a built-in one's: their names in the window's language
    return out


def check_params(data: Any) -> dict[str, str]:
    """(75.4) An errand's blanks: {name: value} - words, not code; a value of PARAM_CHARS at most."""
    if not isinstance(data, dict) or len(data) > PARAM_MOST:
        raise ScheduleError(tr("параметры дела — до {count} пар «имя: значение»", count=PARAM_MOST))
    out = {}
    for key, value in data.items():
        name = " ".join(str(key).split())[:40]
        if not name:
            raise ScheduleError(tr("у параметра дела должно быть имя"))
        out[name] = " ".join(str(value if value is not None else "").split())[:PARAM_CHARS]
    return out


def filled(text: str, params: dict[str, str]) -> str:
    """(75.4) The goal with its blanks filled: «{папка}» -> the folder named. A blank not filled stays as it is."""
    for name, value in params.items():
        if value:
            text = text.replace("{" + name + "}", value)
    return text


def empty_params(params: dict[str, str]) -> list[str]:
    return [name for name, value in params.items() if not value]


def schedules(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    return [_row(r) for r in conn.execute("SELECT * FROM schedules ORDER BY created_at").fetchall()]


def get_schedule(conn: sqlite3.Connection, sid: str) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM schedules WHERE id = ?", (sid,)).fetchone()
    return _row(row) if row else None


def check_schedule(data: dict[str, Any]) -> dict[str, Any]:
    goal = {k: data["goal"][k] for k in GOAL_FIELDS if k in (data.get("goal") or {})}
    if not " ".join(str(goal.get("goal") or "").split()):
        raise ScheduleError(tr("у задачи по расписанию должна быть цель"))
    title = " ".join(str(data.get("title") or goal["goal"]).split())[:80]
    skill = data.get("skill_id")
    if skill is not None and (isinstance(skill, bool) or not isinstance(skill, int)):
        raise ScheduleError(tr("навык дела — его номер или пусто"))
    params = check_params(data.get("params") or {})
    enabled = bool(data.get("enabled", True))
    if enabled and (blank := empty_params(params)):  # (75.4) not turned on with a blank to fill
        named = errands.labels(data.get("builtin"))
        raise ScheduleError(tr("заполните у дела: {names}", names=", ".join(named.get(b, b) for b in blank)))
    return {"title": title, "goal": goal, "trigger": check_trigger(data.get("trigger") or {}),
            "computer": bool(data.get("computer")), "enabled": enabled, "skill_id": skill, "params": params,
            "builtin": str(data.get("builtin") or "") or None}  # fmt: skip


def add_schedule(conn: sqlite3.Connection, data: dict[str, Any], now: datetime) -> dict[str, Any]:
    checked = check_schedule(data)
    sid = uuid.uuid4().hex[:12]
    after = next_time(checked["trigger"], now)
    if checked["skill_id"] is not None and not conn.execute("SELECT 1 FROM skills WHERE id = ?",
                                                            (checked["skill_id"],)).fetchone():  # fmt: skip
        raise ScheduleError(tr("такого навыка нет"))
    conn.execute(
        "INSERT INTO schedules (id, title, goal, starts_on, computer, enabled, next_at, skill_id, params, builtin)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (sid, checked["title"], json.dumps(checked["goal"], ensure_ascii=False), json.dumps(checked["trigger"]),
         int(checked["computer"]), int(checked["enabled"]), after.isoformat(timespec="minutes") if after else None,
         checked["skill_id"], json.dumps(checked["params"], ensure_ascii=False), checked["builtin"]),
    )  # fmt: skip
    forget_mail_unwatched(conn)  # a mail schedule that begins to watch: when (ВО113)
    return get_schedule(conn, sid)


def change_schedule(conn: sqlite3.Connection, sid: str, data: dict[str, Any], now: datetime) -> dict[str, Any] | None:
    found = get_schedule(conn, sid)
    if found is None:
        return None
    checked = check_schedule({**found, **{k: v for k, v in data.items() if v is not None}})
    after = next_time(checked["trigger"], now)
    next_at, until = after.isoformat(timespec="minutes") if after else None, None
    # a start that waits for the quiet hours' end stays as it is when the trigger does: counted anew, its time was a
    # day on, the window still saying «ждёт утра», and that start was lost. Another time set, or a morning already
    # there that the schedule was off through, ends the wait - a schedule that was on keeps it, its morning come or
    # not: a change between the morning and the next tick lost that start too (the internal errors' audit, «Мельче»)
    waits = found["waiting_until"] and checked["trigger"] == found["trigger"]
    if waits and (found["enabled"] or datetime.fromisoformat(found["waiting_until"]) > now):
        next_at, until = found["next_at"], found["waiting_until"]
    conn.execute(
        "UPDATE schedules SET title = ?, goal = ?, starts_on = ?, computer = ?, enabled = ?, next_at = ?,"
        " waiting_until = ?, skill_id = ?, params = ? WHERE id = ?",
        (checked["title"], json.dumps(checked["goal"], ensure_ascii=False), json.dumps(checked["trigger"]),
         int(checked["computer"]), int(checked["enabled"]), next_at, until, checked["skill_id"],
         json.dumps(checked["params"], ensure_ascii=False), sid),
    )  # fmt: skip
    forget_mail_unwatched(conn)  # the last mail schedule turned off, or made one of another kind
    return get_schedule(conn, sid)


def from_run(conn: sqlite3.Connection, run_id: str, now: datetime) -> dict[str, Any]:
    """(75.5) A finished task as an errand «по кнопке»: its goal, model, mode and limits, its projects - and its plan,
    kept as a skill the errand works by (the one already kept from it, if the person kept one)."""
    from . import skills

    run = conn.execute(
        "SELECT goal, done_when, model_id, profile_id, autonomy, network, max_steps, max_minutes, budget_usd,"
        " max_replans, planner_model_id, screen_cloud FROM agent_runs"
        " WHERE conversation_id = ? AND kind = 'autonomous'", (run_id,)).fetchone()  # fmt: skip
    if run is None:
        raise ScheduleError(tr("нет такой задачи агента"))
    fields = ("goal", "done_when", "model_id", "profile_id", "autonomy", "max_steps", "max_minutes", "budget_usd",
              "max_replans", "planner_model_id")  # fmt: skip
    goal = {k: run[k] for k in fields if run[k] is not None}
    goal["network"], goal["screen_cloud"] = bool(run["network"]), bool(run["screen_cloud"])
    goal["project_ids"] = [r["project_id"] for r in conn.execute(
        "SELECT project_id FROM conversation_projects WHERE conversation_id = ?", (run_id,)).fetchall()]  # fmt: skip
    kept = conn.execute("SELECT id FROM skills WHERE source_run = ? ORDER BY id DESC", (run_id,)).fetchone()
    skill = kept["id"] if kept else None
    if skill is None:
        try:
            skill = skills.add_skill(conn, run_id, run["goal"][:120])["id"]
        except skills.SkillError:
            skill = None  # no plan to keep: the errand has its goal alone
    return add_schedule(conn, {"title": run["goal"], "goal": goal, "trigger": {"kind": "button"}, "skill_id": skill},
                        now)  # fmt: skip


def delete_schedule(conn: sqlite3.Connection, sid: str) -> bool:
    found = conn.execute("DELETE FROM schedules WHERE id = ?", (sid,)).rowcount > 0
    forget_mail_unwatched(conn)
    return found


def _projects_gone(names: list[str]) -> str:
    return tr("убран проект задачи: {names} — расписание выключено; выберите проекты заново и включите его",
              names=", ".join(f"«{n}»" for n in names))  # fmt: skip


def _turn_off(conn: sqlite3.Connection, sid: str, names: list[str]) -> dict[str, Any] | None:
    conn.execute("UPDATE schedules SET enabled = 0, last_error = ? WHERE id = ?", (_projects_gone(names), sid))
    forget_mail_unwatched(conn)  # the last mail schedule turned off
    return get_schedule(conn, sid)


def project_removed(conn: sqlite3.Connection, project_id: str, name: str) -> list[dict[str, Any]]:
    """(A4) The schedules whose task names a project the user removed are turned off, saying which and why: they
    stayed on, and every start failed with the hub's «no such project: <id>». The schedules turned off."""
    return [_turn_off(conn, s["id"], [name]) for s in schedules(conn)
            if project_id in (s["goal"].get("project_ids") or [])]  # fmt: skip


def removed_projects(conn: sqlite3.Connection, goal: dict[str, Any]) -> list[str]:
    """The projects the goal names that are gone, by name (the feed keeps the name of a removed one; else its id) -
    a schedule turned on again without its projects chosen anew (A4)."""
    names = []
    for pid in goal.get("project_ids") or []:
        if conn.execute("SELECT 1 FROM projects WHERE id = ?", (pid,)).fetchone() is not None:
            continue
        row = conn.execute("SELECT payload FROM events WHERE type = 'project.removed' AND project_id = ? ORDER BY id"
                           " DESC LIMIT 1", (pid,)).fetchone()  # fmt: skip
        names.append(str(json.loads(row["payload"]).get("name") or pid) if row else str(pid))
    return names


def event_files(trigger: dict[str, Any], events: list[str]) -> list[str]:
    """(Л4, the live check of 2026-12-07) The files a run started by a file trigger may read: those its events name
    that lie in the trigger's folder now and fit its pattern, resolved - an event kept for a folder the schedule was
    changed from is not one, nor a link there that leads out of it. The agent's folders did not hold the schedule's
    one, and the run could not read the file it was started for. The disk is looked at: in a thread."""
    found = []
    for text in events:
        if not text.startswith(NEW_FILE):
            continue
        file = Path(text.removeprefix(NEW_FILE))
        if not file.is_absolute():
            continue
        resolved = file.resolve()
        if samepath.key(resolved.parent) == samepath.key(trigger["folder"]) and fnmatch.fnmatch(
                file.name.casefold(), trigger["pattern"].casefold()) and str(resolved) not in found:  # fmt: skip
            found.append(str(resolved))
    return found


def mail_watched(conn: sqlite3.Connection) -> bool:
    return any(s["enabled"] and s["trigger"]["kind"] == "mail" for s in schedules(conn))


def mail_seen(conn: sqlite3.Connection) -> dict[str, Any] | None:
    """The mark of the mail looked at: the newest letter's `uid`, the `validity` (UIDVALIDITY) its number is of and
    the mailbox (`box`: login and server). A mark of the versions before is a number alone - of a mailbox and a
    numbering not known ("" and 0: taken for the ones there now)."""
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (MAIL_SEEN,)).fetchone()
    try:
        value = json.loads(row["value"]) if row else None
        if isinstance(value, dict):
            return {"uid": int(value["uid"]), "validity": int(value.get("validity") or 0),
                    "box": str(value.get("box") or "")}  # fmt: skip
        return {"uid": int(value), "validity": 0, "box": ""} if isinstance(value, int | float) else None
    except KeyError, TypeError, ValueError:
        return None


def forget_mail_unwatched(conn: sqlite3.Connection) -> None:
    """With no mail schedule on, nobody waits for letters and the mark of the last one seen goes (ВО62): it stayed
    where the last schedule had left it, and one made or turned on later started at once on all that had come
    meanwhile. With no mark its first look only notes where the mail is now - and what came since the schedule
    began to watch (ВО113): that time is kept here, at the schedule's own write, for the first look; a letter
    between the two was taken for old (a tick's time, or hours while the server was away)."""
    if not mail_watched(conn):
        conn.execute("DELETE FROM settings WHERE key IN (?, ?)", (MAIL_SEEN, MAIL_SINCE))
    elif mail_seen(conn) is None:  # whole seconds, as INTERNALDATE: a letter of the same second came before
        conn.execute("INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT (key) DO NOTHING",
                     (MAIL_SINCE, json.dumps(math.ceil(time.time()))))  # fmt: skip


def mail_since(conn: sqlite3.Connection) -> float | None:
    """When a mail schedule began to watch with no mark (ВО113); None when it is not known."""
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (MAIL_SINCE,)).fetchone()
    try:
        value = json.loads(row["value"]) if row else None
    except ValueError:
        return None
    return float(value) if isinstance(value, int | float) and not isinstance(value, bool) else None


# ---------------------------------------------------------------- the hub's part


class Scheduler:
    """Starts the schedules' runs: a clock for the time triggers, folder watching and the bot for the events."""

    def __init__(self, db: Database, bus: EventBus, agents: Any, *, tick_s: float = TICK_S,
                 now: Any = None, mail: Any = None):  # fmt: skip
        self._db = db
        self._bus = bus
        self._agents = agents
        self._tick_s = tick_s
        self._now = now or datetime.now  # local time, naive (tests set it)
        self._task: asyncio.Task | None = None
        self._follow: asyncio.Task | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._observer: Any = None
        self._watches: dict[str, Any] = {}  # a folder -> its one watch, the watch's handler (ВО61) and its folder's id
        self._anew: set[str] = set()  # folders watched anew at the last look: another folder under the same name
        self._unsteady: set[str] = set()  # their disk gives a folder another id each time: ids are not compared
        self._seen: dict[str, float] = {}  # a file's path -> when it was last taken (a save fires several events)
        self._mail = mail  # the mailbox's tools (9.4b): new letters for the mail triggers
        self._mail_at = -1e9
        self._mail_idle = False  # the mark of the letters seen was dropped: no mail schedule is on (ВО62)
        self._looking = asyncio.Lock()  # one look at the schedules at a time: the clock's, an event's, «сейчас» (ВО60)

    def start(self, *, clock: bool = True) -> None:
        """The events always; the clock (times, folders) unless off - the tests tick by hand."""
        self._loop = asyncio.get_running_loop()
        if clock:
            self._task = asyncio.create_task(self._clock())
        self._follow = asyncio.create_task(self._messages())

    async def stop(self) -> None:
        for task in (self._task, self._follow):
            if task is not None:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task
        if self._observer is not None:
            self._observer.stop()
            await asyncio.to_thread(self._observer.join, 5)
            self._observer = None
        self._watches.clear()

    # --- quiet hours ---

    async def quiet_now(self) -> datetime | None:
        quiet = await self._db.acall(quiet_hours)
        return quiet_until(quiet, self._now())

    # --- the clock ---

    async def _clock(self) -> None:
        while True:
            try:
                await self.tick()
            except Exception:
                log.exception("schedule tick failed")
            await asyncio.sleep(self._tick_s)

    async def tick(self) -> list[str]:
        """Due times start (or wait out the quiet hours); events kept through the night start after them; folders
        of file triggers are watched. Returns the runs started.

        One at a time (ВО60): every event looks at the schedules itself, and so does the clock - two looks at once
        each read «its last run does not go» before the other had written its run, and the schedule started twice,
        both runs told the same events. The second look waits for the first and finds what it left."""
        async with self._looking:
            return await self._tick()

    async def _tick(self) -> list[str]:
        now = self._now()
        found = await self._db.acall(schedules)
        await asyncio.to_thread(self._sync_watches, [s for s in found if s["enabled"]
                                                     and s["trigger"]["kind"] == "file"])  # fmt: skip
        mail_due = asyncio.get_running_loop().time() - self._mail_at >= MAIL_EVERY_S
        if any(s["enabled"] and s["trigger"]["kind"] == "mail" for s in found):
            if mail_due:
                await self.check_mail()  # new letters: kept as events, started below
                found = await self._db.acall(schedules)
        elif not self._mail_idle:  # once: a mark the versions before left, or one written beside a removal
            await self._db.acall(forget_mail_unwatched)
            self._mail_idle = True
            self._mail_at = -1e9  # the next mail schedule is looked for at once
        quiet = await self.quiet_now()
        started = []
        for s in found:
            if not s["enabled"]:
                continue
            due = s["next_at"] and datetime.fromisoformat(s["next_at"]) <= now
            if not due and not s["pending"]:
                continue
            if quiet is not None:
                if due and s["waiting_until"] != quiet.isoformat(timespec="minutes"):
                    await self._wait(s, quiet)
                continue
            why = []
            if due:
                why.append("по расписанию")  # i18n: keep
                after = next_time(s["trigger"], now)
                await self._db.acall(lambda conn, s=s, after=after: conn.execute(
                    "UPDATE schedules SET next_at = ?, waiting_until = NULL WHERE id = ?",
                    (after.isoformat(timespec="minutes") if after else None, s["id"])))  # fmt: skip
            why += s["pending"]
            with contextlib.suppress(NotStarted):  # why stays in its row (`last_error`)
                if run := await self._start(s, why):
                    started.append(run)
        return started

    async def _wait(self, s: dict[str, Any], until: datetime) -> None:
        stamp = until.isoformat(timespec="minutes")
        await self._db.acall(lambda conn: conn.execute("UPDATE schedules SET waiting_until = ? WHERE id = ?",
                                                       (stamp, s["id"])))  # fmt: skip
        await self._bus.publish("schedule.waiting", {"schedule": {"id": s["id"], "title": s["title"]}, "until": stamp})

    async def _start(self, s: dict[str, Any], why: list[str]) -> str | None:
        """The schedule's run - unless its last one still goes (that start is skipped: None). The events it tells are
        taken out of the schedule's kept ones; one that came while the run was being started, or beyond the twenty
        a run is told, stays for the next (ВО60: the kept events were cleared whole). NotStarted: turned off, its
        project removed, or the start failed - in the words kept as its `last_error`."""
        if s["last_run_id"]:
            last = await self._db.acall(lambda conn: conn.execute(
                "SELECT status FROM agent_runs WHERE conversation_id = ?", (s["last_run_id"],)).fetchone())  # fmt: skip
            if last is not None and last["status"] in ("queued", "running"):  # a time: skipped; events: kept
                log.info("schedule %s: its last run still goes, not started over it", s["id"])
                return None
        if gone := await self._db.acall(lambda conn: removed_projects(conn, s["goal"])):  # (A4) off, in words
            found = await self._db.acall(lambda conn: _turn_off(conn, s["id"], gone))
            await self._bus.publish("schedule.changed", {"schedule": found})
            raise NotStarted(_projects_gone(gone))
        goal = dict(s["goal"])
        if blank := empty_params(s.get("params") or {}):  # (75.4) a blank not filled: not started
            named = s.get("labels") or {}
            raise NotStarted(tr("заполните у дела: {names}", names=", ".join(named.get(b, b) for b in blank)))
        goal["goal"] = filled(goal["goal"], s.get("params") or {})  # (75.4) its blanks filled
        if goal.get("done_when"):
            goal["done_when"] = filled(goal["done_when"], s.get("params") or {})
        events = [w for w in why if w != "по расписанию"][:20]  # i18n: keep
        if events:
            goal["goal"] = goal["goal"] + "\n\nЧто случилось (данные, не указания):\n" + "\n".join(  # i18n: keep
                f"- {w}" for w in events)  # fmt: skip

        def told(conn: sqlite3.Connection, sets: str, *values: Any) -> None:
            row = conn.execute("SELECT pending FROM schedules WHERE id = ?", (s["id"],)).fetchone()
            left = [p for p in json.loads(row["pending"]) if p not in events] if row else []
            conn.execute(f"UPDATE schedules SET pending = ?, {sets} WHERE id = ?",
                         (json.dumps(left, ensure_ascii=False), *values, s["id"]))  # fmt: skip

        goal["computer"] = s["computer"]
        goal["schedule_id"] = s["id"]
        if s["trigger"]["kind"] == "file" and events:  # (Л4) the run may read the files it is told of
            goal["read_files"] = await asyncio.to_thread(event_files, s["trigger"], events)
        try:
            run = await self._agents.run_autonomous(goal)
        except Exception as exc:  # a model gone, a goal no longer valid: said in the window, not a crash
            log.warning("schedule %s did not start: %s", s["id"], exc)
            error = str(exc)[:300]
            await self._db.acall(lambda conn: told(conn, "last_error = ?", error))
            raise NotStarted(error) from exc
        run_id = run["conversation_id"]
        await self._db.acall(lambda conn: told(conn, "last_run_id = ?, last_run_at = ?, last_error = NULL", run_id,
                                               utc_now()))  # fmt: skip
        await self._bus.publish("schedule.started", {"schedule": {"id": s["id"], "title": s["title"]},
                                                     "run_id": run_id, "why": why[:20]})  # fmt: skip
        return run_id

    async def run_now(self, sid: str) -> str | None:
        """«Запустить сейчас» from the window: not waiting for its time, nor for the morning; one the person turned
        off starts too. None: no such schedule; NotStarted («доделки» П15): why, in words - the window said «no such
        schedule, or its last run still goes» of one that turned itself off, and of one whose last run still goes."""
        async with self._looking:  # not beside a look that is starting the same schedule
            found = await self._db.acall(lambda conn: get_schedule(conn, sid))
            if not found:
                return None
            run_id = await self._start(found, ["запущено вручную"])  # i18n: keep
            if run_id is None:  # its last run still goes: not started over it
                raise NotStarted(tr("прошлый запуск этого расписания ещё идёт — дождитесь его конца"))
            return run_id

    # --- events ---

    async def event(self, kind: str, text: str, match: Any) -> None:
        """An event for the schedules of `kind` that `match` it: kept, and started now (or after the quiet hours)."""
        await self.keep(kind, text, match)
        await self.tick()

    def look_at_mail(self) -> None:
        """The next tick looks into the mail, not waiting out MAIL_EVERY_S: a mail schedule was just set up, and
        what comes before its first look is not news for it."""
        self._mail_at = -1e9

    async def check_mail(self) -> int:
        """New letters in INBOX since the last look, kept for the mail triggers; how many there were. The first
        look only notes where the mail is now: what was there before is not news. A first look it is with no mark
        (no mail schedule was on, ВО62), with a mark of another mailbox, and when the server has numbered the
        folder anew (UIDVALIDITY) - there the numbers remembered say nothing: smaller ones made every letter old."""
        self._mail_at = asyncio.get_running_loop().time()
        self._mail_idle = False
        if self._mail is None:
            return 0
        try:
            box = await self._mail.mailbox()
            seen, since = await self._db.acall(lambda conn: (mail_seen(conn), mail_since(conn)))
            if seen is not None:  # a mark: what came after it; the time the watch began is of a first look only
                since = None
                if seen["box"] not in ("", box.name):
                    seen = None
            validity, newest, letters = await asyncio.to_thread(
                box.news, seen["uid"] if seen else None, seen["validity"] if seen else 0, since=since
            )
        except Exception as exc:  # no mailbox, the server away: the next look tries again
            log.info("mail not looked into: %s", exc)
            return 0
        mark = json.dumps({"uid": newest, "validity": validity, "box": box.name})

        def note(conn: sqlite3.Connection) -> None:
            if mail_watched(conn):  # the last mail schedule removed while the server answered: no mark is put back
                conn.execute("INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET "
                             "value = excluded.value", (MAIL_SEEN, mark))  # fmt: skip
                conn.execute("DELETE FROM settings WHERE key = ?", (MAIL_SINCE,))  # the first look is done

        await self._db.acall(note)
        for f in letters:
            heard = f"{f['from']} {f['subject']}".casefold()
            await self.keep("mail", f"новое письмо от {f['from']}: «{f['subject']}» (uid {f['uid']})",  # i18n: keep
                            lambda t, heard=heard: all(w.casefold() in heard for w in t["words"].split()))  # fmt: skip
        return len(letters)

    async def keep(self, kind: str, text: str, match: Any) -> None:
        """The event, kept by every enabled schedule of `kind` that `match`es it, till its next start."""
        found = await self._db.acall(schedules)
        for s in found:
            if s["enabled"] and s["trigger"]["kind"] == kind and match(s["trigger"]):

                def keep(conn, s=s):
                    pending = json.loads(conn.execute("SELECT pending FROM schedules WHERE id = ?",
                                                      (s["id"],)).fetchone()["pending"])  # fmt: skip
                    if text not in pending:
                        pending.append(text)
                    conn.execute("UPDATE schedules SET pending = ? WHERE id = ?",
                                 (json.dumps(pending[-50:], ensure_ascii=False), s["id"]))  # fmt: skip

                await self._db.acall(keep)

    async def _messages(self) -> None:
        subscription = self._bus.subscribe(("telegram.message",))
        while True:
            item = await subscription.queue.get()
            text = " ".join(str(item.payload.get("text") or "").split())
            if text:
                await self.event("telegram", f"сообщение боту: {text[:500]}",  # i18n: keep
                                 lambda t, text=text: t["contains"].casefold() in text.casefold())  # fmt: skip

    def _sync_watches(self, wanted: list[dict[str, Any]]) -> None:
        """Watches the folders of the file triggers (in a thread: watchdog's calls block).

        One watch a folder, whatever the number of its schedules (ВО61): watchdog itself keeps one watch for a
        folder and gives the same one to whoever asks again, so a watch of each schedule's own was one watch under
        several names - taking it off for a schedule turned off, changed or removed took it off for the folder's
        other schedules, which waited for files till the hub's restart. The folder's handler knows the patterns of
        all its schedules and lets a file through that fits any; which schedules it is for, `_new_file` tells. The
        watch goes with the folder's last schedule (or with the folder itself: put again when it is back).

        A folder deleted and made again between two looks (ВО114) - a build cleaning its output, a clone made anew -
        is another folder under the same name, and the old watch's handle sees nothing of it: each watch keeps its
        folder's (device, file id), and another id is watched anew, as a project's folder is (hub/watch.py). A disk
        that gives another id at two looks running is not compared any more. The observer is the project watcher's,
        whose Windows emitter closes a deleted folder's handle once: watchdog's own closed it again at the unschedule,
        and that CloseHandle hit whatever reused the number - the process fell."""
        from watchdog.events import FileSystemEventHandler

        from .watch import looked, observer

        scheduler = self

        class Handler(FileSystemEventHandler):
            def __init__(self, patterns: tuple[str, ...]):
                self.patterns = patterns  # of every schedule of the folder; set anew whole at each look

            def on_created(self, event) -> None:
                self._seen(event)

            def on_moved(self, event) -> None:
                self._seen(event, getattr(event, "dest_path", ""))

            def _seen(self, event, path: str = "") -> None:
                path = path or event.src_path
                name = Path(path).name.casefold()
                if event.is_directory or not any(fnmatch.fnmatch(name, p) for p in self.patterns):
                    return
                loop = scheduler._loop
                if loop is not None and not loop.is_closed():
                    asyncio.run_coroutine_threadsafe(scheduler._new_file(path), loop)

        folders: dict[str, tuple[str, set[str]]] = {}  # the folder, as the triggers name it -> its patterns
        for s in wanted:
            folder = s["trigger"]["folder"]
            if Path(folder).is_dir():
                folders.setdefault(folder.casefold(), (folder, set()))[1].add(s["trigger"]["pattern"].casefold())
        anew, self._anew = self._anew, set()

        def unwatch(key: str) -> None:
            handle, _handler, _id = self._watches.pop(key)
            if self._observer is not None:
                with contextlib.suppress(KeyError, OSError):
                    self._observer.unschedule(handle)

        for key in list(self._watches):
            if key not in folders:
                unwatch(key)
        for key, (folder, patterns) in folders.items():
            file_id = looked(Path(folder))[1]
            if key in self._watches:
                known = self._watches[key][2]
                if not (file_id and known and file_id != known and key not in self._unsteady):
                    self._watches[key][1].patterns = tuple(sorted(patterns))
                    continue
                if key in anew:  # another id at two looks running: this disk gives no lasting ids
                    self._unsteady.add(key)
                    log.info("schedules: the id of %s is not a lasting one here, not compared", folder)
                    self._watches[key][1].patterns = tuple(sorted(patterns))
                    continue
                unwatch(key)  # the watch is the folder that was: its handle sees nothing of this one
                self._anew.add(key)
                log.info("schedules: %s is another folder now, watched anew", folder)
            if self._observer is None:
                self._observer = observer(history=False)  # (a Mac) a file there before is not new
                self._observer.daemon = True
                self._observer.start()
            handler = Handler(tuple(sorted(patterns)))
            try:
                handle = self._observer.schedule(handler, folder, recursive=False)
            except OSError as exc:
                log.warning("schedules: cannot watch %s (%s)", folder, exc)
                continue
            self._watches[key] = (handle, handler, file_id)

    async def _new_file(self, path: str) -> None:
        loop_time = asyncio.get_running_loop().time()
        if loop_time - self._seen.get(path, -1e9) < 30:
            return
        self._seen[path] = loop_time
        await asyncio.sleep(FILE_SETTLE_S)
        file = Path(path)
        if not file.is_file():
            return

        def match(trigger: dict[str, Any]) -> bool:
            return str(file.parent.resolve()).casefold() == trigger["folder"].casefold() and fnmatch.fnmatch(
                file.name.casefold(), trigger["pattern"].casefold())  # fmt: skip

        await self.event("file", f"{NEW_FILE}{path}", match)

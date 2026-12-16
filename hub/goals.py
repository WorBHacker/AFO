"""A chat's goal (stage 11.1, D44, Q26; the user's plan - docs/goal_engine.md): the chat works turn after turn until
the hub's check says the goal is met, a limit is reached, or it needs the human.

Three parts, and only the check closes a goal. The worker is the chat's model with its tools and rights (D17): it
does the work but cannot declare the goal met. The orchestrator is this module - code, not a model: when a turn of
the chat ends (hub/chat.py calls turn_ended) it counts what the goal used, runs the checks and takes one of four ways:
    continue  - not met, the limits are fine: a note of the hub (what is missing, what the user added meanwhile),
                then the next turn;
    achieved  - every criterion is met;
    blocked   - it needs the human: the turn failed (the model, a budget), the judge could not say, nobody can judge
                the criteria in words, or tests were lost twice in a row;
    budget    - a limit is near: from soft_ratio of one on the worker gets its last turn (leave the files working,
                write down what is done and what is left); after it the goal is parked.
Stages (11.5, the user's plan 5, level 2): the contract may split the work into stages, in order. The worker ends a
turn with «STAGE DONE: …» when the stage at work is done; the hub accepts it when its own check finds nothing broken
(files parse, no test lost), and from then on that stage's turns go to the model as one line (`compact`) - the
contract's note, the first of the goal, stays where it is, and the stored conversation stays whole (D14). The user may
change the stages not done yet.
Checkpoints (11.6, hub/checkpoints.py): each git project's files at the goal's start and at each stage done, kept
by refs of the hub's own. Where the loop guard would stop the goal, it goes back to a checkpoint instead and the
worker hears to take another way - in «Песочница» at once (in its copy, never in the project itself), in the project
after a card (the files are the user's); refused, the goal waits for the human as before. The checkpoint is the last
accepted stage's, as often as it takes - never an older one: the stage stays done, so do its files; before any stage
it is the goal's start, once.
Going round in circles (11.4, hub/guard.py): the same failure twice, a pendulum, one file changed turn after turn -
by whoever wrote it, the projects' trees at a turn's start and end say (21.1) -
the next turn investigates (writing and commands refused, the root cause asked for); after that, the human - for a
failure that repeats: a file changed turn after turn is looked into once and the goal goes on (ВО7). The
contract's constraints in the forms the hub can check are refused at the call; three tries in a turn - the human.
Two models (11.7, the user's plan, idea 5) only when the contract names a strong one: it takes the first turn (the
plan), an investigation and the fix after it, and the turn after going back to a checkpoint; the other turns are
the worker's. Each note says who works the turn and why - the window shows it on the note's line (D11). Claude Code
may be the worker, alone: the hub starts its turns the same way, and its guard is a denial of its permission
requests (hub/mcp_server.py).
The user may pause it (the running turn finishes, no next one starts), resume it (a parked one with higher limits),
clear it, and write to it while it works: steering, read at the start of the next turn. Active goals go on after a
hub restart (D16). «Пауза» and «Снять» come at any moment, a check's too: its command is ended, what it found is kept
and decides nothing; a status is written only over the one it was decided on, in one step with the look (`_status`).

The check has two contours (Q26, hub/judge.py). First without a model: each criterion "command" runs in a hub
terminal of its project (in «Песочница» - in the worktree) and must end with its exit code; the files changed since
the goal began must still parse; no test may be removed, skipped or commented out (that is REGRESSED by itself). A
failure goes straight back to the worker - the command's last lines, the file and line. When all of that is clean,
the judge - the model of the role «Проверка цели», or the one the goal names, that only reads - compares the
contract with the diff and the output and says ACHIEVED / INCOMPLETE / REGRESSED with what is missing; its word goes
to the worker. With no judge a goal of commands is met by them; one with criteria in words waits for the human.

The contract lives apart from the conversation (migrations 031-032); each check is only appended (D14), and the notes
between turns are stored as the hub's messages of the chat, visible like the rest.
"""

from __future__ import annotations

import asyncio
import contextlib
import dataclasses
import json
import logging
import re
import sqlite3
import time
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from common import samepath
from common.i18n import N_, tr
from common.logging_setup import log_task_exception

from . import approvals, checkpoints, commands, fit, guard, judge, sandbox, shellwords, store
from .autonomous import NOTE
from .chat import ChatService, Limits, Outcome, spent_tokens
from .claude_code import PROVIDER as CLAUDE_CODE
from .db import Database, utc_now
from .events import EventBus
from .gateway import GatewayError
from .projects import ProjectError, get_project
from .secret_filter import clean
from .store import MessageRow
from .tools import ToolError

log = logging.getLogger("hub.goals")

OPEN = ("active", "paused", "blocked", "budget")
DEFAULTS = {"max_turns": 25, "max_tokens": 500_000, "max_minutes": 60, "soft_ratio": 0.88}  # Q26
BOUNDS = {"max_turns": (1, 500), "max_tokens": (1_000, 50_000_000), "max_minutes": (1, 24 * 60)}
EFFORTS = ("low", "medium", "high", "xhigh", "max")
TURN_STEPS = 30  # tool steps within one turn of a goal (a chat's own answer has as many, 31.3)
MINUTES_LOOK_S = 5.0  # how often at most the watch on a turn looks at the goal's minutes (`_minutes`, ВО13)
MAX_CRITERIA = 10
MAX_CONSTRAINTS = 20
MAX_MILESTONES = 8
MILESTONE_CHARS = 200
SUMMARY_CHARS = 300  # a stage's «STAGE DONE» line, kept
STAGE_DONE = re.compile(r"^\W*(?:STAGE DONE|ЭТАП ГОТОВ)\W*:\s*(?P<said>.+?)\s*$", re.M | re.I)  # i18n: keep
CHECK_TIMEOUT_S = 300  # a criterion's command, by default
TAIL_LINES = 30  # of a failed criterion's command, for the worker
STOPPED = "stopped: the goal was paused or cleared while it ran"  # a criterion's command the person's word ended
NOT_RUN = "was not run: the check was stopped"  # and those after it
NOT_RUN_STOPPING = "was not run: the hub stops"  # («доделки» П5) a criterion's command not started once the hub stops
TITLE_CHARS = 48
NO_JUDGE = "none"  # `judge_model_id` that says: no judge, not even the role's (the proving ground's exams, D45)
REGRESSED_AGAIN = N_("второй раз подряд потеряно то, что работало (тесты или ограничения)")
ACCEPTED_HEAD = (
    "The user accepted the changes of the tests made so far ({by}): what was removed, skipped or renamed "
    "until now is not counted as lost any more. Go on with the goal; do not remove, skip or weaken tests."
)
ASK_PERSON = N_(": решите, как быть, и продолжите или снимите цель")  # left out of an exam's table (D45)
HARD = ("plan", "investigate", "fix", "another_way")  # the turns a goal's strong model takes (11.7)
PLAN_LINE = ("THIS TURN IS THE STRONG MODEL'S (the contract's choice): lay out the plan and do its hardest part. A "
             "lighter model takes the next turns - write the plan down in your answer, step by step.")  # fmt: skip


class GoalError(ValueError):
    status = 422


class GoalConflict(GoalError):
    status = 409


class GoalMissing(GoalError):
    status = 404


# ---------------------------------------------------------------- the contract as data


def _limits(data: Any, base: dict[str, Any]) -> dict[str, Any]:
    """The goal's limits: `base` with what `data` asks, each within its bounds."""
    data = data if isinstance(data, dict) else {}
    out = dict(base)
    for key, (low, high) in BOUNDS.items():
        value = data.get(key)
        if value is None:
            continue
        if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
            raise GoalError(tr("{key}: целое число от {low} до {high}", key=key, low=low, high=high))
        out[key] = value
    ratio = data.get("soft_ratio")
    if ratio is not None:
        if isinstance(ratio, bool) or not isinstance(ratio, int | float) or not 0.5 <= ratio <= 1.0:
            raise GoalError(tr("soft_ratio: доля от 0,5 до 1,0"))
        out["soft_ratio"] = float(ratio)
    return out


def _attached(conn: sqlite3.Connection, conversation_id: str) -> list:
    attached = []
    for pid in store.conversation_projects(conn, conversation_id):
        with contextlib.suppress(ProjectError):
            attached.append(get_project(conn, pid))
    return attached


def _project_of(attached: list, ref: Any, n: int) -> str:
    """The chat's attached project a criterion runs in: by id or by name; the only one when it says none."""
    ref = str(ref or "").strip()
    if not ref and len(attached) == 1:
        return attached[0].id
    found = next((p for p in attached if p.id == ref or p.name.casefold() == ref.casefold()), None)
    if found is None:
        names = ", ".join(f"«{p.name}»" for p in attached) or tr("ни одного")
        raise GoalError(tr("критерий {n}: назовите проект, где он выполняется, — один из подключённых к чату ({names})",
                           n=n, names=names))  # fmt: skip
    return found.id


def check_contract(conn: sqlite3.Connection, conversation_id: str, data: dict[str, Any]) -> dict[str, Any]:
    """The goal as the user set it, checked: what is wanted, the criteria, the constraints, the worker, the limits."""
    if not store.conversation_exists(conn, conversation_id):
        raise GoalMissing("no such conversation")
    if conn.execute("SELECT 1 FROM agent_runs WHERE conversation_id = ?", (conversation_id,)).fetchone():
        raise GoalError(tr("это задача агента: у неё своя цель"))
    objective = " ".join(str(data.get("objective") or "").split())[:4000]
    if not objective:
        raise GoalError(tr("напишите, в чём цель"))
    criteria = check_criteria(data.get("criteria"), _attached(conn, conversation_id))
    milestones = check_milestones(data.get("milestones") or [])
    constraints = data.get("constraints") or []
    if not isinstance(constraints, list):
        raise GoalError(tr("`constraints` — список правил"))
    constraints = [" ".join(str(c).split())[:500] for c in constraints if str(c).strip()]
    if len(constraints) > MAX_CONSTRAINTS:
        raise GoalError(tr("не больше {count} ограничений", count=MAX_CONSTRAINTS))
    model_id = str(data.get("model_id") or "")
    model = store.get_model(conn, model_id) if model_id else None
    if model is None:
        raise GoalError(tr("выберите модель, которая работает над целью"))
    if not model["enabled"]:
        raise GoalError(tr("модель «{model}» сейчас недоступна", model=model["name"] or model_id))
    strong_id = str(data.get("strong_model_id") or "") or None
    strong = None
    if strong_id == model_id:
        strong_id = None  # the same model: nothing to switch to
    if strong_id:
        strong = store.get_model(conn, strong_id)
        if strong is None or not strong["enabled"]:
            raise GoalError(
                tr("сильная модель «{model}» сейчас недоступна", model=(strong or {}).get("name") or strong_id)
            )
    _check_workers(conn, conversation_id, model, strong, criteria)
    effort = str(data.get("effort") or "medium")
    if effort not in EFFORTS:
        raise GoalError(tr("effort: одно из {efforts}", efforts=", ".join(EFFORTS)))
    limits = _limits(data.get("limits"), DEFAULTS)
    # the judge (11.2): the one named, else the role «Проверка цели» (read again at each check while none is named)
    named = str(data.get("judge_model_id") or "") or None
    judge_id = None if named == NO_JUDGE else named or judge.role_model(conn)
    if judge_id:  # said now, not after the first turn
        try:
            judge.check_model(conn, judge_id, _attached(conn, conversation_id))
        except judge.JudgeError as exc:
            raise GoalError(str(exc)) from None
    return {"objective": objective, "criteria": criteria, "constraints": constraints, "model_id": model_id,
            "strong_model_id": strong_id, "effort": effort, "judge_model_id": named, "milestones": milestones,
            **limits}  # fmt: skip


def _check_workers(conn: sqlite3.Connection, conversation_id: str, model: dict, strong: dict | None,
                   criteria: list[dict[str, Any]]) -> None:  # fmt: skip
    """Who may work on the goal (11.7). Claude Code alone, and not in «Песочница»: it works in the project itself
    (hub/claude_code.py). A cloud worker not on a criterion in a project only local models may see: the check's
    output goes to it in the notes (D10). With two models each sees the whole chat: a cloud one only where every
    project allows the cloud."""
    pair = [m for m in (model, strong) if m is not None]
    if strong is not None and any(m["provider"] == CLAUDE_CODE for m in pair):
        raise GoalError(tr("Claude Code работает над целью один: без сильной модели и не в её роли"))
    if model["provider"] == CLAUDE_CODE and store.context_settings(conn, conversation_id)["mode"] == "sandbox":
        raise GoalError(tr("Claude Code работает в самом проекте, а не в «Песочнице»: выберите чату другие права или "
                           "другую модель"))  # fmt: skip
    local_only = [p for p in _attached(conn, conversation_id) if not p.cloud_ok]
    names = ", ".join(f"«{p.name}»" for p in local_only)
    cloud = [m for m in pair if m["locality"] == "cloud"]
    if strong is not None and cloud and local_only:
        raise GoalError(tr("«{model}» — облачная модель, а {projects} видят только локальные модели (D10): при двух "
                           "моделях обе видят весь чат — выберите локальные или разрешите облако в настройках проекта",
                           model=cloud[0]["name"], projects=names))  # fmt: skip
    if model["locality"] != "cloud":
        return
    for n, c in enumerate(criteria, 1):
        found = next((p for p in local_only if p.id == c.get("project_id")), None)
        if found is not None:
            raise GoalError(tr("критерий {n}: «{project}» видят только локальные модели (D10), а «{model}» — облачная: "
                               "вывод проверки ушёл бы ей", n=n, project=found.name, model=model["name"]))  # fmt: skip


def worker(goal: dict[str, Any], hard: str) -> tuple[str, str]:
    """The model of the goal's next turn and why it is the strong one (11.7): `hard` - the kind of turn (HARD), ""
    for the worker's own; the strong model only when the contract names one."""
    if goal.get("strong_model_id") and hard:
        return goal["strong_model_id"], hard
    return goal["model_id"], ""


def on_card(model: dict[str, Any] | None) -> bool:
    """Whether the model works on this computer's card (61.8): a local one, not Claude Code (Anthropic's model)."""
    return model is not None and model["locality"] == "local" and model["provider"] != CLAUDE_CODE


def check_milestones(raw: Any, done: int = 0) -> list[str]:
    """A goal's stages (11.5): a list of titles, in order - `done` of them done already count too."""
    if not isinstance(raw, list):
        raise GoalError(tr("`milestones` — список этапов"))
    found = [" ".join(str(m).split()) for m in raw if str(m).strip()]
    if done + len(found) > MAX_MILESTONES:
        raise GoalError(tr("не больше {count} этапов", count=MAX_MILESTONES))
    if any(len(m) > MILESTONE_CHARS for m in found):
        raise GoalError(tr("этап — не длиннее {count} знаков", count=MILESTONE_CHARS))
    return found


def check_criteria(raw: Any, attached: list) -> list[dict[str, Any]]:
    """A goal's criteria - or a coordinator's task's (16.3, D50) - checked: each a command that only looks at a
    project (`attached`: where it may run) with the exit code it must end with, or a rule in words for the judge."""
    if not isinstance(raw, list) or not raw:
        raise GoalError(tr("у цели нужен хотя бы один критерий: команда и её код выхода или правило словами"))
    if len(raw) > MAX_CRITERIA:
        raise GoalError(tr("не больше {count} критериев", count=MAX_CRITERIA))
    criteria = []
    for n, item in enumerate(raw, 1):
        if not isinstance(item, dict):
            raise GoalError(tr("критерий {n}: объект — {{command, project, expected_exit_code}} или {{rule}}", n=n))
        kind = item.get("kind") or ("command" if item.get("command") else "semantic")
        if kind == "semantic":
            rule = " ".join(str(item.get("rule") or "").split())[:1000]
            if not rule:
                raise GoalError(tr("критерий {n}: напишите правило словами", n=n))
            criteria.append({"kind": "semantic", "rule": rule})
            continue
        if kind != "command":
            raise GoalError(tr("критерий {n}: kind — command или semantic", n=n))
        try:
            command = commands.command_of(item)
        except ToolError as exc:
            raise GoalError(tr("критерий {n}: {error}", n=n, error=exc)) from None
        if (approvals.destructive("run_command", {"command": command})
                or approvals.network("run_command", {"command": command})
                or approvals.hub_data("run_command", {"command": command})):  # fmt: skip
            raise GoalError(tr("критерий {n}: «{command}» что-то меняет, ходит в сеть или читает данные самого хаба — "
                               "проверка только смотрит на проект", n=n, command=command))  # fmt: skip
        expected = item.get("expected_exit_code", 0)
        timeout = item.get("timeout_s", CHECK_TIMEOUT_S)
        for name, value in (("expected_exit_code", expected), ("timeout_s", timeout)):
            if isinstance(value, bool) or not isinstance(value, int):
                raise GoalError(tr("критерий {n}: `{name}` — целое число", n=n, name=name))
        path = item.get("path") or ""
        if not isinstance(path, str):
            raise GoalError(tr("критерий {n}: `path` — папка внутри проекта", n=n))
        criteria.append({"kind": "command", "project_id": _project_of(attached, item.get("project"), n),
                         "command": command, "path": path.strip(), "expected_exit_code": expected,
                         "timeout_s": max(1, min(timeout, commands.MAX_TIMEOUT_S))})  # fmt: skip
    return criteria


def create_goal(conn: sqlite3.Connection, conversation_id: str, contract: dict[str, Any], *, by: str) -> str:
    if goal_of(conn, conversation_id) is not None:
        raise GoalConflict("the chat has a goal already: clear it first")
    goal_id = uuid.uuid4().hex[:12]
    conn.execute(
        "INSERT INTO goals (id, conversation_id, objective, constraints, model_id, effort, max_turns, max_tokens,"
        " max_seconds, soft_ratio, created_by, judge_model_id, strong_model_id)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (goal_id, conversation_id, contract["objective"], json.dumps(contract["constraints"], ensure_ascii=False),
         contract["model_id"], contract["effort"], contract["max_turns"], contract["max_tokens"],
         contract["max_minutes"] * 60, contract["soft_ratio"], by, contract.get("judge_model_id"),
         contract.get("strong_model_id")),
    )  # fmt: skip
    for n, c in enumerate(contract["criteria"], 1):
        conn.execute(
            "INSERT INTO goal_criteria (goal_id, n, kind, project_id, command, path, expected_exit_code, timeout_s,"
            " rule) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (goal_id, n, c["kind"], c.get("project_id"), c.get("command"), c.get("path", ""),
             c.get("expected_exit_code"), c.get("timeout_s"), c.get("rule")),
        )  # fmt: skip
    conn.executemany("INSERT INTO goal_milestones (goal_id, n, title) VALUES (?, ?, ?)",
                     [(goal_id, n, title) for n, title in enumerate(contract.get("milestones") or [], 1)])  # fmt: skip
    return goal_id


def _row(conn: sqlite3.Connection, row: sqlite3.Row) -> dict[str, Any]:
    goal = dict(row)
    goal["constraints"] = json.loads(row["constraints"])
    goal["max_minutes"] = round(row["max_seconds"] / 60)
    goal["used"] = round(used(goal), 3)
    found = conn.execute(
        "SELECT c.*, p.name AS project_name FROM goal_criteria c LEFT JOIN projects p ON p.id = c.project_id"
        " WHERE c.goal_id = ? ORDER BY c.n",
        (row["id"],),
    ).fetchall()
    goal["criteria"] = [{k: v for k, v in dict(c).items() if k != "goal_id"} | {"verified": bool(c["verified"])}
                        for c in found]  # fmt: skip
    goal["milestones"] = [{k: v for k, v in dict(m).items() if k != "goal_id"} for m in conn.execute(
        "SELECT * FROM goal_milestones WHERE goal_id = ? ORDER BY n", (row["id"],))]  # fmt: skip
    return goal


def get_goal(conn: sqlite3.Connection, goal_id: str) -> dict[str, Any]:
    row = conn.execute("SELECT * FROM goals WHERE id = ?", (goal_id,)).fetchone()
    if row is None:
        raise GoalMissing("no such goal")
    return _row(conn, row)


def goal_of(conn: sqlite3.Connection, conversation_id: str) -> dict[str, Any] | None:
    """The chat's open goal (active, paused, blocked or parked), or None."""
    row = conn.execute(
        f"SELECT * FROM goals WHERE conversation_id = ? AND status IN ({', '.join('?' * len(OPEN))})",
        (conversation_id, *OPEN),
    ).fetchone()
    return _row(conn, row) if row is not None else None


def latest_goal(conn: sqlite3.Connection, conversation_id: str) -> dict[str, Any] | None:
    """The open goal, else the last one the chat had (achieved or cleared)."""
    row = conn.execute("SELECT * FROM goals WHERE conversation_id = ? ORDER BY created_at DESC, rowid DESC LIMIT 1",
                       (conversation_id,)).fetchone()  # fmt: skip
    return _row(conn, row) if row is not None else None


def unchecked(conn: sqlite3.Connection, goal: dict[str, Any]) -> bool:
    """(Problem 156, Ф5) Whether the goal's last counted turn has no check of its own: each counted turn gets one,
    but a check the hub's stop cut short (П5) is not kept. Not an investigator's turn (11.4): it is not checked."""
    if not goal["turns_used"] or goal["investigating"]:
        return False
    last = conn.execute("SELECT max(turn) FROM goal_checks WHERE goal_id = ?", (goal["id"],)).fetchone()[0]
    return (last or 0) < goal["turns_used"]


def checks(conn: sqlite3.Connection, goal_id: str, limit: int = 20) -> list[dict[str, Any]]:
    """The goal's checks, the newest last."""
    rows = conn.execute("SELECT * FROM goal_checks WHERE goal_id = ? ORDER BY id DESC LIMIT ?",
                        (goal_id, limit)).fetchall()  # fmt: skip
    return [{**dict(r), "results": json.loads(r["results"]), "missing": json.loads(r["missing"])}
            for r in reversed(rows)]  # fmt: skip


def tests_lost(goal: dict[str, Any], check: dict[str, Any] | None) -> list[str]:
    """The tests the goal's last check found lost, while the goal stands over it for the human (ВО14): what
    «Принять изменения тестов» accepts. Nothing - nothing to accept."""
    if goal["status"] not in ("blocked", "paused") or not check or check["verdict"] != "REGRESSED":
        return []
    return next((r.get("lost") or [] for r in check["results"] if r.get("kind") == "tests"), [])


def steering(conn: sqlite3.Connection, goal_id: str, *, pending: bool = True) -> list[dict[str, Any]]:
    where = " AND taken_at IS NULL" if pending else ""
    rows = conn.execute(f"SELECT * FROM goal_steering WHERE goal_id = ?{where} ORDER BY id", (goal_id,)).fetchall()
    return [dict(r) for r in rows]


def used(goal: dict[str, Any]) -> float:
    """How much of its nearest limit the goal used: 1.0 - a limit is reached."""
    return max(goal["turns_used"] / goal["max_turns"], goal["tokens_used"] / goal["max_tokens"],
               goal["seconds_used"] / goal["max_seconds"])  # fmt: skip


def usage_line(goal: dict[str, Any], *, ahead: int = 1) -> str:
    return (f"Turn {goal['turns_used'] + ahead} of {goal['max_turns']} · tokens {goal['tokens_used']} of "
            f"{goal['max_tokens']} · minutes {goal['seconds_used'] / 60:.0f} of {goal['max_minutes']}.")  # fmt: skip


def _limit_words(goal: dict[str, Any]) -> str:
    """Which limit is the nearest, in the user's words."""
    shares = [(goal["turns_used"] / goal["max_turns"],
               tr("ходов {used} из {limit}", used=goal["turns_used"], limit=goal["max_turns"])),
              (goal["tokens_used"] / goal["max_tokens"],
               tr("токенов {used} из {limit}", used=goal["tokens_used"], limit=goal["max_tokens"])),
              (goal["seconds_used"] / goal["max_seconds"],
               tr("минут {used:.0f} из {limit}", used=goal["seconds_used"] / 60,
                  limit=goal["max_minutes"]))]  # fmt: skip
    return max(shares)[1]


# ---------------------------------------------------------------- the notes the worker reads


def criteria_text(goal: dict[str, Any]) -> str:
    lines = []
    for c in goal["criteria"]:
        if c["kind"] == "command":
            where = f" in «{c['project_name'] or c['project_id']}»" + (f" (folder {c['path']})" if c["path"] else "")
            lines.append(f"{c['n']}. `{c['command']}`{where} ends with exit code {c['expected_exit_code']}")
        else:
            lines.append(f"{c['n']}. {c['rule']}")
    return "\n".join(lines)


def stages_text(goal: dict[str, Any]) -> str:
    """The stages for the worker (11.5): done ones with their line, the one at work marked; "" with none."""
    stages = goal.get("milestones") or []
    if not stages:
        return ""
    current = next((m["n"] for m in stages if m["status"] == "pending"), None)
    lines = [f"{m['n']}. {m['title']}" + (f"  (done: {m['summary']})" if m["status"] == "done" else "  <- now"
                                          if m["n"] == current else "") for m in stages]  # fmt: skip
    said = ("When the stage marked «now» is done, end your turn with a line «STAGE DONE: what is done, and where» "
            "- the hub checks it and takes you to the next.")  # fmt: skip
    return "STAGES (in order):\n" + "\n".join(lines) + "\n" + said + "\n"


def stage_text(found: dict[str, Any], goal: dict[str, Any]) -> str:
    """What the hub made of the worker's «STAGE DONE» (11.5)."""
    stage = found.get("stage")
    if not stage:
        return ""
    if not stage["accepted"]:
        return f"STAGE DONE was not accepted: {stage['why']}. Fix that, then say it again.\n"
    title = next((m["title"] for m in goal.get("milestones") or [] if m["n"] == stage["n"]), "")
    return f"STAGE {stage['n']} ACCEPTED: {title}.\n"


def start_note(goal: dict[str, Any], *, head: str = "", said: list[str] | None = None) -> str:
    """The first turn's word: the contract and how the work goes (`head`: why it starts again - a restart)."""
    rules = "\n".join(f"- {c}" + (" (the hub refuses it)" if guard.checkable(c) else "") for c in goal["constraints"])
    words = "\n".join(said or [])
    return (
        f'{NOTE} <goal_loop type="start">\n'
        + (f"{head}\n" if head else "")
        + "You work toward a goal over as many turns as it takes (goal mode). After each of your turns the hub checks "
        "the goal itself - it runs the criteria's commands - and tells you what is missing. You cannot declare the "
        "goal met: the check does.\n"
        f"GOAL: {goal['objective']}\n"
        f"DONE WHEN (the hub checks each after every turn):\n{criteria_text(goal)}\n"
        + stages_text(goal)
        + (f"HARD CONSTRAINTS - never break them:\n{rules}\n" if rules else "")
        + f"LIMITS: {goal['max_turns']} turns, {goal['max_tokens']} tokens, {goal['max_minutes']} minutes.\n"
        + (f"THE USER ADDED:\n{words}\n" if words else "")
        + "Work with your tools now. End each turn with two short lines: what you did, what is next. No greetings and "
        "no reports to the user between turns.\n"
        "</goal_loop>"
    )


def missing_text(results: list[dict[str, Any]], extra: list[str] | None = None) -> str:
    """What a check found missing, as lines: the criteria not met, then what else the check found (`extra`: files
    that do not parse, tests lost, the judge's items)."""
    out = []
    for r in results:
        if r.get("met") or r["kind"] not in ("command", "semantic"):
            continue
        if r["kind"] == "semantic":
            out.append(f"- criterion {r['n']} (in words, the judge checks it): {r['rule']}")
            continue
        out.append(f"- criterion {r['n']}: `{r['command']}` {r['why']}" + (
            f". Its last lines:\n{r['tail']}" if r.get("tail") else ""))  # fmt: skip
    return "\n".join([*out, *(f"- {item}" for item in extra or [])])


def check_text(found: dict[str, Any]) -> str:
    missing = missing_text(found["results"], found.get("extra") or [])
    verdict = found.get("verdict") or "INCOMPLETE"
    head = {"REGRESSED": "REGRESSED - something that worked was lost (see below); put it back first",
            "INCOMPLETE": "not met"}.get(verdict, "not met")  # fmt: skip
    text = f"CHECK OF YOUR LAST TURN: {head}.\n{missing}\n" if missing else ""
    return text + (f"THE JUDGE SAYS: {found['feedback']}\n" if found.get("feedback") else "")


def continue_note(goal: dict[str, Any], found: dict[str, Any], said: list[str], *, head: str = "") -> str:
    """The next turn's word (the user's plan 4.1): the goal, what the check found missing, what the user added."""
    words = "\n".join(said)
    return (
        f'{NOTE} <goal_loop type="continuation">\n'
        + (f"{head}\n" if head else "")
        + "The work on the goal goes on. No greetings, no report to the user - go straight to your tools.\n"
        f"GOAL: {goal['objective']}\n"
        + stage_text(found, goal)
        + ("THE USER CHANGED THE STAGES - work by the list below.\n" if goal.get("stages_changed") else "")
        + stages_text(goal)
        + check_text(found)
        + (f"THE USER ADDED WHILE YOU WORKED - it comes first in this step:\n{words}\n" if words else "")
        + f"{usage_line(goal)}\n"
        "Do the next step toward the goal.\n"
        "</goal_loop>"
    )


ROLLBACK = "goal_rollback"  # the card that asks to put a project's files back (11.6)
POINTS = {"start": (N_("начало цели"), "the goal's start")}  # a checkpoint's name: in the user's words, for the model


def point_words(name: str) -> tuple[str, str]:
    """A checkpoint's label: (the window's, the worker's) - «начало цели» / «этап 2»."""
    if name in POINTS:
        return tr(POINTS[name][0]), POINTS[name][1]
    n = name.removeprefix("stage-")
    return tr("этап {n}", n=n), f"stage {n} done"


def rolled_back_note(goal: dict[str, Any], label: str, why: str, files: str) -> str:
    """After going back to a checkpoint (11.6, the user's plan, idea 2): the approach was a dead end - another way."""
    return (
        f'{NOTE} <goal_loop type="rolled_back">\n'
        f"ROLLED BACK: the hub's loop guard found a dead end ({why}), so the files are back as they were at {label} "
        f"({files}). Your last approach did not work: do the work another way, from there.\n"
        f"GOAL: {goal['objective']}\n" + stages_text(goal) + f"{usage_line(goal)}\n"
        "</goal_loop>"
    )


INVESTIGATED = ("INVESTIGATION DONE: your tools are back. Make the fix you found - at the root cause, not another "
                "guess.")  # fmt: skip


def investigation_note(goal: dict[str, Any], found: dict[str, Any], why: str) -> str:
    """The investigator's turn (the user's plan, idea 3): no writing, no commands - find the root cause."""
    return (
        f'{NOTE} <goal_loop type="investigation">\n'
        f"The hub's loop guard: {why}. So for this one turn writing and commands are refused.\n"
        f"GOAL: {goal['objective']}\n"
        + check_text(found)
        + "Find the root cause: read the code around the failure, follow the calls, compare with what the criteria "
        "expect. End this turn with two things: the root cause you found, and the exact fix you will make next turn "
        "(the file and what changes). Your tools for writing and commands come back next turn.\n"
        f"{usage_line(goal)}\n"
        "</goal_loop>"
    )


def last_turn_note(goal: dict[str, Any], found: dict[str, Any], said: list[str]) -> str:
    """The last turn before the limit (the user's plan 4.2): stop experimenting, leave it working, hand it over."""
    words = "\n".join(said)
    return (
        f'{NOTE} <goal_loop type="budget_limit">\n'
        f"The goal's limit is almost used up ({usage_line(goal, ahead=0)}). This is your LAST turn before the hub "
        "stops the work.\n"
        f"GOAL: {goal['objective']}\n"
        "Do only this:\n"
        "1. Start nothing new - no refactoring, no new modules.\n"
        "2. Leave every file you changed in a working state - no half-written code.\n"
        "3. End with a handover report: what is done and checked; where the work stopped (the file and the line); "
        "what to do when the goal is resumed.\n"
        + check_text(found)
        + (f"THE USER ADDED WHILE YOU WORKED:\n{words}\n" if words else "")
        + "</goal_loop>"
    )


# ---------------------------------------------------------------- the goal's draft (the plan's «goal compiler», 7.6)

DRAFT_SYSTEM = """You turn what a user wants into a goal contract for an AI worker. The worker works on it turn after \
turn in the user's projects; after each turn the hub checks the contract's criteria itself.
Make it measurable. Prefer criteria the hub can run: one {shell} command line in an attached project and the exit \
code that means done - the project's tests, a build, a check such as `{file_check}`. Add a criterion in words \
only for what no command can check. A command only looks: never install, download, \
push or delete. A bigger goal may be split into 2 to 6 stages, in order (`milestones`, short titles); a small \
one needs none. Add the hard constraints the wish implies (what must not be touched). The hub refuses breaking three \
forms of them itself - write a constraint so when it fits: «не трогать: path, ...» (no writing there; a folder ends \
with /, a pattern like *.lock), «только: path, ...» (writing only there), «не запускать: command, ...» (such commands \
refused) - in English «don't touch:», «only:», «never run:». Suggest limits: turns (5 to 40) and minutes. Write the \
objective, the rules and the constraints in the user's language.
Answer with JSON only:
{"objective": "...", "criteria": [{"command": "...", "project": "<an attached project's name>", \
"expected_exit_code": 0}, {"rule": "..."}], "milestones": ["..."], "constraints": ["..."], \
"limits": {"max_turns": 20, "max_minutes": 60}}"""  # i18n: keep
# the shell a terminal of the hub runs: PowerShell, a Mac's zsh (M1.6)
DRAFT_SYSTEM = DRAFT_SYSTEM.replace("{shell}", shellwords.name()).replace("{file_check}", shellwords.FILE_CHECK)
DRAFT_FORM = '{"objective": ..., "criteria": [...], "constraints": [...], "limits": {...}}'
MANIFESTS = ("package.json", "pyproject.toml", "pytest.ini", "setup.cfg", "Cargo.toml", "go.mod", "Makefile",
             "CMakeLists.txt", "build.gradle", "pom.xml")  # fmt: skip
LISTED = 60  # a project's top-level names the draft sees
MANIFEST_LINES = 40


def draft_context(projects: list, *, cloud: bool) -> str:
    """What the draft's model learns of the chat's projects: the top level and the build files - for a cloud model
    only of projects that allow the cloud (D10), the others by name (blocking: the disk)."""
    parts = []
    for p in projects:
        if cloud and not p.cloud_ok:
            parts.append(f'<project name="{p.name}">only local models may see it</project>')
            continue
        try:
            names = sorted(n.name + ("/" if n.is_dir() else "") for n in p.root.iterdir() if not n.name.startswith("."))
        except OSError:
            names = []
        found = [f"{name}:\n" + clean("\n".join((p.root / name).read_text(encoding="utf-8", errors="replace")
                                               .splitlines()[:MANIFEST_LINES]))
                 for name in MANIFESTS if (p.root / name).is_file()]  # fmt: skip
        parts.append(f'<project name="{p.name}">\nTOP LEVEL: {", ".join(names[:LISTED])}\n' + "\n".join(found) +
                     "\n</project>")  # fmt: skip
    return "\n".join(parts) or "(no project is attached: criteria in words only, or the chat's own folder)"


def read_draft(text: str, project_names: list[str]) -> dict[str, Any] | None:
    """The draft's JSON made fit for the contract form: what does not fit is left out (and said in `notes`) - a
    field of another kind than the form has too (ВО14, the small one: `"criteria": 5` was a TypeError, a 500 on
    /goal/draft; `"constraints"` as one line - a constraint a letter)."""
    start, end = text.find("{"), text.rfind("}")
    try:
        data = json.loads(text[start : end + 1]) if 0 <= start < end else None
    except json.JSONDecodeError:
        data = None
    if not isinstance(data, dict) or not str(data.get("objective") or "").strip():
        return None
    notes: list[str] = []
    criteria = []
    listed = data.get("criteria")
    if listed is not None and not isinstance(listed, list):
        notes.append(tr("критерии в ответе модели не списком — добавьте их сами"))
        listed = []
    for item in listed or []:
        if not isinstance(item, dict):
            continue
        command = " ".join(str(item.get("command") or "").split())
        if command:
            if (approvals.destructive("run_command", {"command": command})
                    or approvals.network("run_command", {"command": command})
                    or approvals.hub_data("run_command", {"command": command})):  # fmt: skip
                notes.append(tr("команда «{command}» убрана: проверка только смотрит", command=command))
                continue
            project = str(item.get("project") or "")
            match = next((n for n in project_names if n.casefold() == project.casefold()), None)
            if match is None and project_names:
                match = project_names[0]
            code = item.get("expected_exit_code", 0)
            criteria.append({"kind": "command", "command": command, "project": match or "",
                             "expected_exit_code": code if isinstance(code, int) and not isinstance(code, bool)
                             else 0})  # fmt: skip
        elif str(item.get("rule") or "").strip():
            criteria.append({"kind": "semantic", "rule": " ".join(str(item["rule"]).split())[:1000]})
    limits = data.get("limits") if isinstance(data.get("limits"), dict) else {}
    out_limits = {}
    for key in ("max_turns", "max_minutes"):
        low, high = BOUNDS[key]
        value = limits.get(key)
        if isinstance(value, int) and not isinstance(value, bool):
            out_limits[key] = max(low, min(value, high))
    said = data.get("constraints")
    said = [said] if isinstance(said, str) else said if isinstance(said, list) else []  # one line is one of them
    constraints = [" ".join(str(c).split())[:500] for c in said if c is not None and str(c).strip()]
    raw = data.get("milestones") if isinstance(data.get("milestones"), list) else []
    stages = [" ".join(str(m).split())[:MILESTONE_CHARS] for m in raw if str(m).strip()][:MAX_MILESTONES]
    return {"objective": " ".join(str(data["objective"]).split())[:4000], "criteria": criteria[:MAX_CRITERIA],
            "constraints": constraints[:MAX_CONSTRAINTS], "limits": out_limits, "notes": notes,
            **({"milestones": stages} if stages else {})}  # fmt: skip


def _problems(found: dict[str, Any]) -> list[str]:
    """What the hub's own check found broken - files that do not parse, tests lost - not the judge's words."""
    said_by_judge = set((found.get("judge") or {}).get("missing") or [])
    return [x for x in found.get("extra") or [] if x not in said_by_judge]


def _hub_note(row: MessageRow) -> bool:
    return row.role == "user" and any(b.get("hub") for b in row.content)


PLAN_CHARS = 6000  # the first turn's words kept through the fold (19.5)


def compacted(history: list[MessageRow], done: list[dict[str, Any]], start: int | None,
              keep_plan: bool = False) -> list[MessageRow]:  # fmt: skip
    """The history with each stage `done` as one line (11.5): from after the notes that opened it (the first of them
    the contract) to its last message, the stage's turns are one message of the worker - «[STAGE n DONE - turns a-b]
    title: its line»; the context layers stay. A stage the user wrote in is left as it is. `keep_plan` (the contract
    names a strong model, 11.7): what its first turn said - the plan it wrote for the lighter model - stays in the
    first stage's line, as the contract stays (19.5)."""
    lo, first_turn = (start or 0) - 1, 1
    plan = _first_words(history, lo) if keep_plan else ""
    for stage in sorted(done, key=lambda m: m["n"]):
        hi = stage["closed_seq"]
        turns = f"turn {stage['turn']}" if stage["turn"] == first_turn else f"turns {first_turn}-{stage['turn']}"
        line = f"[STAGE {stage['n']} DONE - {turns}] {stage['title']}: {stage['summary']}"
        if first_turn == 1 and plan:
            line += f"\nWHAT THE GOAL'S FIRST TURN SAID (the plan, kept):\n{plan}"
        history = _fold(history, lo, hi, line)
        lo, first_turn = hi, (stage["turn"] or first_turn) + 1
    return history


def _first_words(history: list[MessageRow], lo: int) -> str:
    """The text of the goal's first turn: its answers after the notes that opened it, to the next note."""
    inside = [row for row in history if row.seq > lo]
    k = 0
    while k < len(inside) and _hub_note(inside[k]):
        k += 1
    said = []
    for row in inside[k:]:
        if row.role == "user":
            break  # the next turn's note, or the user's own words
        if row.role == "assistant":
            said += [b["text"].strip() for b in row.content if b.get("type") == "text" and b.get("text", "").strip()]
    text = "\n".join(said)
    return text if len(text) <= PLAN_CHARS else text[: PLAN_CHARS - 1] + "…"


def _fold(history: list[MessageRow], lo: int, hi: int, line: str) -> list[MessageRow]:
    inside = [i for i, row in enumerate(history) if lo < row.seq <= hi]
    k = 0
    while k < len(inside) and _hub_note(history[inside[k]]):
        k += 1  # the notes that opened the stage stay
    gone = []
    for i in inside[k:]:
        row = history[i]
        if row.role == "system":
            continue  # the context layers stay
        if row.role == "user" and not _hub_note(row):
            return history  # the user's own words are never folded away
        gone.append(i)
    if not gone:
        return history
    first = history[gone[0]]
    one = MessageRow(0, first.seq, "assistant", None, [{"type": "text", "text": line}], first.created_at)
    drop = set(gone)
    return [kept for i, row in enumerate(history) for kept in ([one] if i == gone[0] else []) + (
        [row] if i not in drop else [])]  # fmt: skip


FOLD_AT = 0.6  # a goal's request past this share of the model's room folds its old turns («Стабилизация» 2026-11-27)
KEEP_TURNS = 2  # the last turns stay whole
KEEP_RESULTS = 3  # a turn too long by itself: its last tool results stay whole
WORDS_KEPT = 400  # of what a folded turn said last
FOLDED = ("[EARLIER TURNS OF THIS GOAL, FOLDED BY THE HUB to keep room in your context - one line each: its tool calls "
          "and what it said last. The files are on disk as those turns left them: read one again when you need "
          "it.]")  # fmt: skip
USER_ADDED = re.compile(r"THE USER ADDED[^\n]*:\n(.*?)(?:\nTurn \d+ of |\n</goal_loop>|$)", re.DOTALL)
CHECKED = re.compile(r"CHECK OF YOUR LAST TURN: ([^\n]*)\n(?:- )?([^\n]*)")
EXIT = re.compile(r"exit code (-?\d+)")
TARGETS = ("path", "command", "url", "query", "pattern")  # what a call names, by its arguments


def _turn_note(row: MessageRow) -> bool:
    """The hub's note that opens a goal's turn (start, continuation, investigation, …)."""
    return _hub_note(row) and any("<goal_loop" in (b.get("text") or "") for b in row.content)


def fold_point(history: list[MessageRow], start: int, upto: int) -> int:
    """Where the request should fold to now, past `upto` when it can (`folded`): the start of the turn before the
    last KEEP_TURNS-1 - every turn before it goes as a line; when that is no further, a point in the last turn before
    its last KEEP_RESULTS tool results. Never past the user's own words."""
    turns = [row.seq for row in history if row.seq >= start and _turn_note(row)]
    if not turns:
        return upto
    cap = next((row.seq for row in history if row.seq > turns[0] and row.role == "user" and not _hub_note(row)),
               None)  # fmt: skip
    candidates = []
    if len(turns) > KEEP_TURNS:
        candidates.append(turns[-KEEP_TURNS])
    results = [row.seq for row in history if row.seq > turns[-1] and row.role == "tool"]
    if len(results) > KEEP_RESULTS:
        candidates.append(results[-KEEP_RESULTS])
    for point in candidates:
        if point > upto and (cap is None or point <= cap):
            return point
    return upto


def turn_numbers(history: list[MessageRow], start: int) -> dict[int, int]:
    """Each goal turn's note -> the turn's number (1 - the first): of the stored conversation, before stages fold."""
    return {row.seq: n for n, row in enumerate((r for r in history if r.seq >= start and _turn_note(r)), 1)}


def folded(history: list[MessageRow], start: int, upto: int, numbers: dict[int, int] | None = None
           ) -> list[MessageRow]:  # fmt: skip
    """The request's history with the goal's turns before `upto` folded: the contract (the goal's first note) stays,
    then the context layers no later message replaced (one system message), then the turns as one message of lines
    (`FOLDED`, the stages done in it as they were); the turn `upto` falls in keeps its messages, its tool results
    before `upto` and the long arguments of their calls as a one-line note (`_called`; «Стабилизация» 2026-11-27: the
    user's word - compact before the chat is full,
    and what is done two steps back goes from the context). `numbers`: the turns' numbers (`turn_numbers`) - where
    stages are folded, fewer notes are left. The stored conversation stays whole (D14)."""
    if not upto:
        return history
    turns = [row.seq for row in history if row.seq >= start and _turn_note(row)]
    if not turns:
        return history
    contract = turns[0]
    whole = max(s for s in turns if s <= upto) if upto >= contract else contract  # the turn upto falls in
    latest: dict[str, int] = {}  # each context layer's last message
    for row in history:
        if row.role == "system":
            for block in row.content:
                if block.get("type") == "context":
                    latest[block.get("key", "")] = row.seq
    before, inside, after = [], [], []
    for row in history:
        (before if row.seq <= contract else inside if row.seq < whole else after).append(row)
    layers = [b for row in inside if row.role == "system" for b in row.content
              if b.get("type") != "context" or latest.get(b.get("key", "")) == row.seq]  # fmt: skip
    lines = _turn_lines([row for row in inside if row.role != "system"], numbers or {})
    out = list(before)
    if layers:
        first = next(row for row in inside if row.role == "system")
        out.append(dataclasses.replace(first, content=layers))
    if lines:
        first = next(row for row in inside if row.role != "system")
        out.append(MessageRow(0, first.seq, "assistant", None, [{"type": "text", "text": "\n".join([FOLDED, *lines])}],
                              first.created_at))  # fmt: skip
    done = {b.get("id") for row in after if row.role == "tool" and row.seq < upto for b in row.content}
    for row in after:
        if row.role == "tool" and row.seq < upto:
            row = dataclasses.replace(row, content=[_noted(b) for b in row.content])
        elif row.role == "assistant" and row.seq < upto and (content := [_called(b, done) for b in row.content]
                                                             ) != row.content:  # fmt: skip
            row = dataclasses.replace(row, content=content, provider_raw=None)  # its raw blocks would bring it back
        out.append(row)
    return out


def _noted(block: dict[str, Any]) -> dict[str, Any]:
    text = block.get("output")
    if block.get("type") != "tool_result" or not isinstance(text, str) or len(text) <= fit.TOOL_MIN:
        return block
    return {**block, "output": fit.STUB.format(name=block.get("name") or "инструмент", chars=len(text))}  # i18n: keep


CALL_FOLDED = "[folded by the hub: {chars} characters - this call is done; what it wrote is on disk, read it if needed]"


def _called(block: dict[str, Any], done: set) -> dict[str, Any]:
    """A call of a long turn whose result is folded: its long arguments - the text a write_file wrote, an edit's
    strings - as a note too (portion 5 of «Стабилизация», a live goal on a 16K window, 2026-11-28: six files of 3 KB
    in one turn kept the window 93 % full, folds or not)."""
    args = block.get("input")
    if block.get("type") != "tool_call" or block.get("id") not in done or not isinstance(args, dict):
        return block
    shorter = {k: CALL_FOLDED.format(chars=len(v)) if isinstance(v, str) and len(v) > fit.TOOL_MIN else v
               for k, v in args.items()}  # fmt: skip
    return block if shorter == args else {**block, "input": shorter}


def _turn_lines(rows: list[MessageRow], numbers: dict[int, int]) -> list[str]:
    """One line per goal turn in `rows` (the first is turn 1, its note - the contract - already kept; `numbers`: a
    note's turn): its calls - each with what it named and how it ended - and its last words; what the user added
    and the check it began with; a stage's line (`compacted`) as it is."""
    groups: list[tuple[int, MessageRow | None, list[MessageRow]]] = [(1, None, [])]
    for row in rows:
        if _turn_note(row):
            groups.append((numbers.get(row.seq, groups[-1][0] + 1), row, []))
        else:
            groups[-1][2].append(row)
    out = []
    for n, note, body in groups:
        if note is None and not body:
            continue
        results = {b.get("id"): b for row in body if row.role == "tool" for b in row.content
                   if b.get("type") == "tool_result"}  # fmt: skip
        calls: dict[str, int] = {}
        words, stages = "", []
        for row in body:
            if row.role != "assistant":
                continue
            text = "".join(b.get("text", "") for b in row.content if b.get("type") == "text").strip()
            if not row.id and text.startswith("[STAGE "):
                stages.append(text)
                continue
            words = text or words
            for b in row.content:
                if b.get("type") == "tool_call":
                    call = _call_line(b, results.get(b.get("id")))
                    calls[call] = calls.get(call, 0) + 1
        said = "; ".join(f"{c} ×{k}" if k > 1 else c for c, k in calls.items())
        line = f"TURN {n}: " + (said or "no tool calls")
        if words:
            line += f". It said last: «{words if len(words) <= WORDS_KEPT else words[: WORDS_KEPT - 1] + '…'}»"
        text = "".join(b.get("text", "") for b in note.content) if note is not None else ""
        if checked := CHECKED.search(text):
            line += f"\n  It began after the check: {checked[1]}" + (f" ({checked[2][:200]})" if checked[2] else "")
        if added := USER_ADDED.search(text):
            line += f"\n  The user added before it: {added[1].strip()}"
        out += [*stages, line]
    return out


def _call_line(call: dict[str, Any], result: dict[str, Any] | None) -> str:
    """A tool call as a folded turn tells it: its name, what it named, how it ended."""
    args = call.get("input") if isinstance(call.get("input"), dict) else {}
    target = next((str(args[k]) for k in TARGETS if isinstance(args.get(k), str) and args[k]), "")
    line = call.get("name") or "tool"
    if target:
        line += f" {target if len(target) <= 120 else target[:119] + '…'}"
    output = (result or {}).get("output")
    output = output if isinstance(output, str) else ""
    if result is None:
        return line + " (no result)"
    if code := EXIT.search(output[:200]):
        return line + f" -> exit {code[1]}"
    if result.get("error"):
        first = output.strip().splitlines()[0] if output.strip() else "failed"
        return line + f" -> error: {first[:100]}"
    return line


def limit_words(resets: float) -> str:
    """Why a goal of Claude Code waits (20.3): its subscription's limit, and until when (`resets` - 0: not said)."""
    if not resets:
        return tr("лимит подписки Claude Code исчерпан — продолжите цель, когда он сбросится")
    at = datetime.fromtimestamp(resets)
    when = at.strftime("%H:%M") if at.date() == datetime.now().date() else at.strftime("%d.%m %H:%M")
    return tr("лимит подписки Claude Code до {when} — потом продолжите цель", when=when)


def _iso(at: datetime) -> str:
    return at.isoformat(timespec="milliseconds").replace("+00:00", "Z")  # as the database keeps times


def waiting(asked: list[tuple[str, str | None]], since: datetime, until: datetime) -> float:
    """The seconds of a turn (`since` to `until`) its cards waited for the human (19.7): each from asked to answered
    (one still open - to the turn's end), the time two of them waited together counted once."""
    spans = []
    for created, decided in asked:
        start = max(datetime.fromisoformat(created), since)
        end = min(datetime.fromisoformat(decided) if decided else until, until)
        if end > start:
            spans.append((start, end))
    total, reached = 0.0, since
    for start, end in sorted(spans):
        if end > reached:
            total += (end - max(start, reached)).total_seconds()
            reached = end
    return total


def _found_of(check: dict[str, Any]) -> dict[str, Any]:
    """A stored check as the notes read it (the next turn after a pause or a restart)."""
    criteria = [r for r in check["results"] if r.get("kind") in ("command", "semantic")]
    extra = next((r for r in check["results"] if r.get("kind") == "found"), {})
    return {"results": criteria, "extra": extra.get("extra") or [], "feedback": extra.get("feedback") or "",
            "verdict": check["verdict"]}  # fmt: skip


# ---------------------------------------------------------------- the orchestrator


@dataclasses.dataclass
class _Check:
    """The end of a chat's turn as the goal works through it (`turn_ended`): what the turn used, its check, the way
    on. Kept while that goes on: what «Пауза», «Снять» and «Стоп» need of the check (ВО5), and the turn asked for
    meanwhile - no turn of the goal begins beside it (ВО9)."""

    runs: bool = False  # the check itself: from `goal.checking` to its `goal.check` - the window's «проверка»
    commands: bool = True  # its criteria's commands are still ahead or run now; after them - the hub's look, the judge
    terminal: str = ""  # the terminal its command runs in now
    stopped: bool = False  # the person's word ended its commands before they were through: it decides nothing
    then: Callable[[], Awaitable[None]] | None = None  # a turn asked for meanwhile: begun when this is through
    # whose work this is: the turn it begins itself is the way on, not a turn beside it
    task: asyncio.Task | None = dataclasses.field(default_factory=asyncio.current_task)


class _Watched:
    """The terminals as a goal's check starts its commands in them (ВО5): which terminal a command runs in is known
    while it runs - `commands.execute` says it only when the command is over - and one that starts after the check
    was stopped is ended at once."""

    def __init__(self, terminals: Any, check: _Check):
        self._terminals = terminals
        self._check = check

    async def create(self, **how: Any) -> dict[str, Any]:
        info = await self._terminals.create(**how)
        self._check.terminal = info["id"]
        if self._check.stopped:  # stopped while it was starting
            with contextlib.suppress(Exception):
                await self._terminals.kill(info["id"])
        return info

    def __getattr__(self, name: str) -> Any:
        return getattr(self._terminals, name)


class Goals:
    """Sets, pauses, resumes and clears chats' goals; after each turn of such a chat checks it and goes on, or not."""

    def __init__(self, db: Database, bus: EventBus, chat: ChatService, judging: judge.Judge):
        self._db = db
        self._bus = bus
        self._chat = chat
        self._judge = judging  # what changed and the judge's verdict (11.2)
        chat.compact = self.compact  # a stage done goes to the model as one line (11.5)
        self._offers: dict[str, asyncio.Task] = {}  # a card asking to go back to a checkpoint, by goal (11.6)
        self._locks: dict[str, asyncio.Lock] = {}  # one check at a time per chat
        self._counted: set[str] = set()  # chats whose running turn is the goal's: it counts even if paused meanwhile
        self._began: dict[str, dict[str, str]] = {}  # a goal's turn running: its projects' trees at its start (21.1)
        self._laned: set[str] = set()  # chats whose goal's turn holds the card's queue (61.8) till the turn ends
        self._later: dict[str, asyncio.Task] = {}  # goal -> its turn waiting in that queue: one at most (ВО9)
        self._folded: dict[str, tuple[str, int]] = {}  # chat -> (its goal, the message its request folds to: compact)
        self._checking: dict[str, _Check] = {}  # chats whose turn's end is worked through now (`turn_ended`)
        self._asked: set[str] = set()  # goals this hub has asked a turn for: none the last hub left at work (ВО68)

    async def left(self) -> list[tuple[str, str]]:
        """The goals the last hub left at work, (chat, goal): read before this hub serves anybody (ВО68) - a goal set
        after that is this hub's own."""
        return await self._db.acall(lambda conn: [(r[0], r[1]) for r in conn.execute(
            "SELECT conversation_id, id FROM goals WHERE status = 'active' ORDER BY created_at")])  # fmt: skip

    async def start(self, found: list[tuple[str, str]] | None = None) -> list[str]:
        """Goals the last hub left at work go on (D16): each active one `found` before the hub served anybody (`left`;
        read now when not given) gets its next turn - not one this hub has asked a turn for meanwhile, nor a goal set
        in its place (the audit of internal errors, ВО68: the start comes after the first catalog read, and a goal
        set or resumed meanwhile had its own waiting turn taken off for one that said «The hub restarted»). The
        chats whose goals went on. (Problem 156, Ф5) A goal whose last turn was counted and not checked - the last
        hub's stop cut its check short (П5) - goes on with that check, not with a new turn; the checks run side by
        side, after the others' turns have begun."""
        if found is None:
            found = await self.left()
        resumed, checks_again = [], []
        for conversation_id, goal_id in found:
            if goal_id in self._asked:
                continue
            goal = await self._db.acall(lambda conn, c=conversation_id: goal_of(conn, c))
            if goal is not None and goal["id"] == goal_id and conversation_id not in self._chat.busy:
                resumed.append(conversation_id)
                if await self._db.acall(lambda conn, g=goal: unchecked(conn, g)):
                    log.info("goal %s: its last turn's check was cut short by the hub's stop: checked again",
                             goal_id)  # fmt: skip
                    checks_again.append(self._recheck(conversation_id, goal))
                    continue
                await self._next(goal, head="The hub restarted: your last turn may have been cut off - look where the "
                                            "work stands first.")  # fmt: skip
        for failed in await asyncio.gather(*checks_again, return_exceptions=True):
            if isinstance(failed, Exception):  # as a turn's end that failed: said, the others go on
                log.error("a goal's check after the restart failed", exc_info=failed)
        return resumed

    async def get(self, conversation_id: str) -> dict[str, Any]:
        def read(conn):
            if not store.conversation_exists(conn, conversation_id):
                raise GoalMissing("no such conversation")
            goal = latest_goal(conn, conversation_id)
            if goal is None:
                return {"goal": None, "checks": [], "steering": []}
            return {"goal": goal, "checks": checks(conn, goal["id"]), "steering": steering(conn, goal["id"])}

        found = await self._db.acall(read)
        # the check itself, not the turn it starts after it - the window's «проверка» stood through that turn
        # («Стабилизация» 2026-11-27, «окно "Цели" не обновляется в реальном времени»)
        found["checking"] = (check := self._checking.get(conversation_id)) is not None and check.runs
        return found

    async def set(self, conversation_id: str, data: dict[str, Any], *, by: str) -> dict[str, Any]:
        """A new goal for the chat (the app's: setting it approves its criteria's commands); its first turn starts."""
        if conversation_id in self._chat.busy:
            raise GoalConflict("the chat is answering now: set the goal when the answer is done")

        def create(conn):
            contract = check_contract(conn, conversation_id, data)
            return get_goal(conn, create_goal(conn, conversation_id, contract, by=by))

        try:
            goal = await self._db.acall(create)
        except sqlite3.IntegrityError:
            raise GoalConflict("the chat has a goal already: clear it first") from None
        await self._baselines(goal)
        await self._bus.publish("goal.set", {"conversation_id": conversation_id, "goal": goal})
        await self._turn(goal, start_note(goal), hard="plan")
        return await self._db.acall(lambda conn: get_goal(conn, goal["id"]))

    async def draft(self, conversation_id: str, text: str, model_id: str) -> dict[str, Any]:
        """A contract drafted by a model from the user's words (the plan's goal compiler): the model of the role
        «Проверка цели», else the chat's own. Nothing is set: the window shows it to be checked and changed."""
        text = text.strip()[:4000]
        if not text:
            raise GoalError(tr("напишите, чего вы хотите"))

        def read(conn):
            if not store.conversation_exists(conn, conversation_id):
                raise GoalMissing("no such conversation")
            chosen = judge.role_model(conn) or model_id
            return chosen, store.get_model(conn, chosen) if chosen else None, _attached(conn, conversation_id)

        chosen, model, projects = await self._db.acall(read)
        role = tr("Проверка цели")  # the role's name as the window shows it
        if model is None or not model["enabled"]:
            raise GoalError(tr("сначала выберите модель чата: она составит цель (или модель роли «{role}»)", role=role))
        if model["provider"] == CLAUDE_CODE:
            raise GoalError(
                tr("Claude Code целей не составляет: выберите другую модель или модель роли «{role}»", role=role)
            )
        context = await asyncio.to_thread(draft_context, projects, cloud=model["locality"] == "cloud")
        names = [p.name for p in projects]
        prompt = clean(f"<projects>\n{context}\n</projects>\n<wish>\n{text}\n</wish>\nWrite the goal contract. "
                       "Answer with the JSON only.")  # fmt: skip
        try:
            found = await self._judge.complete(chosen, DRAFT_SYSTEM, prompt, lambda answer: read_draft(answer, names),
                                               conversation_id=conversation_id, meta={"purpose": "goal_draft"},
                                               form=DRAFT_FORM)  # fmt: skip
        except judge.JudgeError as exc:
            raise GoalError(tr("набросок цели не пришёл: {error}", error=exc)) from None
        kept = ("objective", "criteria", "constraints", "limits", "milestones")
        return {"draft": {k: found[k] for k in kept if k in found}, "notes": found["notes"], "model_id": chosen,
                "cost_usd": found["cost_usd"]}  # fmt: skip

    async def _baselines(self, goal: dict[str, Any]) -> None:
        """Where each git project's files stand as the goal begins: the judge's diff runs from there (11.2) - taken
        once per project, and never of the project itself where the chat's copy could not be made (ВО6)."""
        projects, broken = await self._projects(goal["conversation_id"])
        kept = await self._db.acall(lambda conn: {r[0] for r in conn.execute(
            "SELECT project_id FROM goal_baselines WHERE goal_id = ?", (goal["id"],))})  # fmt: skip
        for project in projects:
            if not judge.is_git(project.root) or project.id in broken or project.id in kept:
                continue
            try:
                tree = await asyncio.to_thread(judge.snapshot, project.root)
            except judge.JudgeError as exc:
                log.warning("goal %s: no starting point for %s: %s", goal["id"], project.name, exc)
                continue
            await self._db.acall(lambda conn, p=project.id, t=tree: conn.execute(
                "INSERT OR REPLACE INTO goal_baselines (goal_id, project_id, tree) VALUES (?, ?, ?)",
                (goal["id"], p, t)))  # fmt: skip
            await self._keep(goal, project, "start", tree)  # the first checkpoint (11.6)

    def _copy(self, root: Path) -> bool:
        """Whether `root` is a «Песочница» copy - a folder inside the hub's own folder of them (ВО6). Only such files
        are the hub's to put back unasked; the chat's mode alone does not say it: a project whose copy could not be
        made comes from the chat as it is (hub/chat.py `_sandboxed`), and its files are the person's."""
        folder = self._chat.sandboxes
        return folder is not None and samepath.inside(root, folder)

    async def _projects(self, conversation_id: str) -> tuple[list, dict[str, str]]:
        """The chat's projects as its tools see them, and - in «Песочница» - those of them whose copy could not be
        made just now: {project id: why}. Such a project is the project itself (ВО6)."""
        projects = await self._chat.tool_projects(conversation_id)
        mode = (await self._db.acall(lambda conn: store.context_settings(conn, conversation_id)))["mode"]
        if mode != "sandbox" or self._chat.sandboxes is None:
            return projects, {}
        broken = self._chat.sandbox_broken.get(conversation_id, {})  # as tool_projects found it a moment ago
        return projects, {p.id: broken[p.id] for p in projects if p.id in broken}

    async def _no_copy(self, conversation_id: str) -> str:
        """Why the goal of a «Песочница» chat cannot work now ("" - it can): a project's copy could not be made, and
        its turn, its checks and its way back would be in the project itself (ВО6)."""
        projects, broken = await self._projects(conversation_id)
        lost = [f"«{p.name}» — {' '.join(broken[p.id].split())[:300]}" for p in projects if p.id in broken]
        return tr("копия «Песочницы» не создана: {why}", why="; ".join(lost)) if lost else ""

    async def _keep(self, goal: dict[str, Any], project, name: str, tree: str | None = None) -> None:
        """A checkpoint of one git project's files (11.6): its commit and ref, and its row. In «Песочница» the commit
        remembers the sandbox's base (19.3)."""
        try:
            base = None
            if self._copy(project.root):
                base = await asyncio.to_thread(sandbox.base_of, project.root, goal["conversation_id"])
            saved = await asyncio.to_thread(checkpoints.save, project.root, goal["id"], name, tree, base)
        except (judge.JudgeError, sandbox.SandboxError) as exc:
            log.warning("goal %s: no checkpoint %s of %s: %s", goal["id"], name, project.name, exc)
            return
        await self._db.acall(lambda conn: conn.execute(
            "INSERT OR REPLACE INTO goal_checkpoints (goal_id, name, project_id, commit_id, tree, turn)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (goal["id"], name, project.id, saved["commit"], saved["tree"], goal["turns_used"])))  # fmt: skip

    async def _checkpoint(self, goal: dict[str, Any], name: str) -> None:
        for project in await self._chat.tool_projects(goal["conversation_id"]):
            if judge.is_git(project.root):
                await self._keep(goal, project, name)

    async def pause(self, conversation_id: str, *, by: str) -> dict[str, Any]:
        """No next turn starts; a turn running now finishes (and counts). A check running now ends at once (ВО5): its
        command is stopped, and what it found decides nothing. A turn that waits for the card waits no more (ВО9)."""
        goal = await self._open(conversation_id)
        waiting = self._later.get(goal["id"])  # as the pause found it
        paused = None
        if goal["status"] == "active":
            paused = await self._status(goal, "paused", tr("на паузе ({by})", by=by), over=("active",))
        if paused is None:  # not at work - or no longer: a check has just stopped or closed it
            goal = await self._open(conversation_id)
            raise GoalConflict(f"the goal is {goal['status']}, not at work")
        if waiting is not None and self._later.get(goal["id"]) is waiting:
            self._unqueue(goal["id"])  # not a turn «Продолжить» has queued since: that one stays
        await self._stop_check(conversation_id)
        return paused

    async def accept_tests(self, conversation_id: str, *, by: str) -> dict[str, Any]:
        """«Принять изменения тестов» (ВО14; the user's word 2026-12-02): the tests the last check found lost are
        the user's to lose. From here on the tests are counted from where the files stand now - each git project's
        tree, the hub's own writes from this moment - and the goal goes back to work; the judge's diff still runs
        from the goal's start, and the judge is told. Only at a goal that stands, its last check with tests lost."""
        goal = await self._open(conversation_id)
        last = await self._db.acall(lambda conn: checks(conn, goal["id"], 1))
        lost = tests_lost(goal, last[0] if last else None)
        if not lost:
            raise GoalConflict("no change of the tests waits to be accepted")
        trees = {}
        for project in await self._chat.tool_projects(conversation_id):
            if not judge.is_git(project.root):
                continue
            try:
                trees[project.id] = await asyncio.to_thread(judge.snapshot, project.root)
            except judge.JudgeError as exc:
                log.warning("goal %s: the tests of %s stay counted from the start: %s", goal["id"], project.name, exc)
                continue
            # kept as a checkpoint (11.6): its ref keeps the tree in git - a tree nothing points at is pruned in time
            await self._keep(goal, project, "tests-accepted", trees[project.id])
        now = utc_now()

        def write(conn):
            conn.executemany("UPDATE goal_baselines SET tests_tree = ? WHERE goal_id = ? AND project_id = ?",
                             [(tree, goal["id"], project_id) for project_id, tree in trees.items()])  # fmt: skip
            conn.execute("UPDATE goals SET tests_accepted_at = ? WHERE id = ?", (now, goal["id"]))

        await self._db.acall(write)
        await self._record(goal, "tests_accepted", None, {"results": [], "extra": []},
                           tr("изменения тестов приняты ({by})", by=by))  # fmt: skip
        await self._bus.publish("goal.tests_accepted", {"conversation_id": conversation_id, "goal_id": goal["id"],
                                                        "by": by, "lost": lost})  # fmt: skip
        return await self.resume(conversation_id, None, by=by, head=ACCEPTED_HEAD.format(by=by))

    async def resume(self, conversation_id: str, limits: dict[str, Any] | None, *, by: str,
                     head: str = "") -> dict[str, Any]:  # fmt: skip
        """Back to work - a parked goal with limits it has not used up yet; the next turn starts. `head`: what the
        worker's note begins with, when it is not «Продолжить» alone (`accept_tests`)."""
        goal = await self._open(conversation_id)
        if goal["status"] == "active":
            raise GoalConflict("the goal is at work already")
        if limits:
            new = _limits(limits, {"max_turns": goal["max_turns"], "max_tokens": goal["max_tokens"],
                                   "max_minutes": goal["max_minutes"], "soft_ratio": goal["soft_ratio"]})  # fmt: skip
            raised = (new["max_turns"], new["max_tokens"], new["max_minutes"] * 60, new["soft_ratio"], goal["id"])
            await self._db.acall(lambda conn: conn.execute(
                "UPDATE goals SET max_turns = ?, max_tokens = ?, max_seconds = ?, soft_ratio = ? WHERE id = ?",
                raised))  # fmt: skip
            goal = await self._db.acall(lambda conn: get_goal(conn, goal["id"]))
        if goal["status"] == "budget":
            if used(goal) >= 1.0:
                raise GoalConflict("its limits are used up: raise them to resume it")
            await self._db.acall(lambda conn: conn.execute("UPDATE goals SET last_turn = 0 WHERE id = ?",
                                                           (goal["id"],)))  # fmt: skip
        resumed = await self._status(goal, "active", "", over=("paused", "blocked", "budget"))
        if resumed is None:  # resumed or cleared in between
            await self._open(conversation_id)  # no open goal any more: said so
            raise GoalConflict("the goal is at work already")
        goal = resumed
        if (offer := self._offers.pop(goal["id"], None)) is not None:
            offer.cancel()  # resumed as it is: the card to go back closes unanswered
        head = head or f"The user resumed the goal ({by})."
        if (check := self._beside(conversation_id)) is not None:
            # the end of its last turn is worked through now - a check «Пауза» stopped, the judge still reading
            # (ВО9): no turn begins beside it. The next one begins when that is over, from what it found
            check.then = lambda: self._resumed(goal["id"], head)
        elif conversation_id not in self._chat.busy:  # else the turn that runs now hands over when it ends
            await self._next(goal, head=head)
        return await self._db.acall(lambda conn: get_goal(conn, goal["id"]))

    async def _resumed(self, goal_id: str, head: str) -> None:
        """The turn «Продолжить» asked for while the last one's end was worked through (`resume`): begun now, if the
        goal still works - `_turn` begins none when that end has begun one itself."""
        goal = await self._db.acall(lambda conn: get_goal(conn, goal_id))
        if goal["status"] == "active":
            await self._next(goal, head=head)

    async def clear(self, conversation_id: str, *, by: str) -> dict[str, Any]:
        """The goal is given up: no next turn (a turn running now finishes; a check running now ends at once, its
        command stopped - ВО5; a turn that waits for the card waits no more - ВО9)."""
        goal = await self._open(conversation_id)
        cleared = await self._status(goal, "cleared", tr("снята ({by})", by=by), over=OPEN, ended=True)
        if cleared is None:  # a check closed it a moment ago
            raise GoalMissing("the chat has no goal")
        if (offer := self._offers.pop(goal["id"], None)) is not None:
            offer.cancel()
        self._unqueue(goal["id"])
        await self._stop_check(conversation_id)
        return cleared

    async def stop(self, conversation_id: str) -> bool:
        """«Стоп» pressed while the goal's check runs - the chat has no answer to stop then (ВО5): the check's
        command is ended, and the goal waits as after a stopped turn. False: no check runs there now."""
        if (check := self._checking.get(conversation_id)) is None or not check.runs:
            return False
        goal = await self._db.acall(lambda conn: goal_of(conn, conversation_id))
        if goal is not None:
            await self._status(goal, "paused", tr("остановлено: проверка прервана"), over=("active",))
        await self._stop_check(conversation_id)
        return True

    async def _stop_check(self, conversation_id: str) -> None:
        """The chat's goal's check, if one runs, is stopped (ВО5): the command at work in it is ended now - its whole
        tree, as a terminal the person stops - and no next one starts. Past its commands (the hub's look, the judge)
        there is nothing to end: it finishes, and the goal's status says whether its word counts."""
        check = self._checking.get(conversation_id)
        if check is None or not check.runs or not check.commands:
            return
        check.stopped = True
        if check.terminal and self._chat.terminals is not None:
            with contextlib.suppress(Exception):  # it ended by itself just now
                await self._chat.terminals.kill(check.terminal)

    async def steer(self, conversation_id: str, text: str, *, by: str) -> dict[str, Any]:
        """The user's word while the goal works: the worker reads it at the start of its next turn."""
        text = text.strip()[:4000]
        if not text:
            raise GoalError(tr("Пустое сообщение"))
        goal = await self._open(conversation_id)
        row_id = await self._db.acall(lambda conn: conn.execute(
            "INSERT INTO goal_steering (goal_id, text, by) VALUES (?, ?, ?)", (goal["id"], text, by)
        ).lastrowid)  # fmt: skip
        await self._bus.publish("goal.steered", {"conversation_id": conversation_id, "goal_id": goal["id"],
                                                 "id": row_id, "text": text})  # fmt: skip
        return {"id": row_id, "text": text}

    async def _open(self, conversation_id: str) -> dict[str, Any]:
        def read(conn):
            if not store.conversation_exists(conn, conversation_id):
                raise GoalMissing("no such conversation")
            return goal_of(conn, conversation_id)

        goal = await self._db.acall(read)
        if goal is None:
            raise GoalMissing("the chat has no goal")
        return goal

    async def _status(self, goal: dict[str, Any], status: str, detail: str, *, over: tuple[str, ...],
                      ended: bool = False, subscription: float | None = None) -> dict | None:  # fmt: skip
        """The goal's status, kept and told - written only over one of `over`, in one step with the look (ВО5): what
        the person pressed a moment ago, or what a check found, is not written over - None then, and nothing is
        told. `subscription`: it waits for Claude Code's limit to reset (20.3) - when (0: not said), for the window's
        and Telegram's notice."""
        now = utc_now()

        def write(conn):
            marks = ", ".join("?" * len(over))
            done = conn.execute(
                f"UPDATE goals SET status = ?, detail = ?, updated_at = ?, ended_at = ? WHERE id = ? AND status IN"
                f" ({marks})", (status, detail, now, now if ended else None, goal["id"], *over)).rowcount  # fmt: skip
            return get_goal(conn, goal["id"]) if done else None

        changed = await self._db.acall(write)
        if changed is None:
            return None
        # a run of the proving ground (D45) is not the person's goal: its end is told by the exam, not by a notice
        await self._bus.publish("goal.status", {"conversation_id": goal["conversation_id"], "goal_id": goal["id"],
                                                "status": status, "detail": detail, "goal": changed,
                                                "proving": goal["conversation_id"] in self._chat.proving,
                                                "subscription": subscription})  # fmt: skip
        return changed

    # ---------- after a turn ----------

    async def turn_ended(self, conversation_id: str, outcome: Outcome) -> None:
        """A turn of the chat ended (hub/chat.py): what the goal used, the check, and the way on."""
        self._free_lane(conversation_id)  # its turn's place in the card's queue: the next one's (61.8)
        lock = self._locks.setdefault(conversation_id, asyncio.Lock())
        async with lock:
            # from here - nothing was awaited since the lock was free - till this is through, no turn of the chat's
            # goal begins beside it (ВО9), only the one it begins itself: one asked for meanwhile is left in
            # `check.then` (`_left`, `resume`)
            check = self._checking[conversation_id] = _Check()
            try:
                await self._turn_ended(conversation_id, outcome, check)
            finally:
                self._checking.pop(conversation_id, None)
                # «Продолжить», a new goal, a turn whose place on the card came meanwhile: begun now, whatever
                # became of this turn's end - nobody else will begin it (the hub stopping: after the restart)
                if check.then is not None and not self._chat.stopping:
                    await check.then()

    async def _turn_ended(self, conversation_id: str, outcome: Outcome, check: _Check) -> None:
        """`turn_ended`, under the chat's lock: what the turn used is said at once (`goal.counted`), the check
        runs between `goal.checking` and its `goal.check`."""
        goal = await self._db.acall(lambda conn: goal_of(conn, conversation_id))
        mine = conversation_id in self._counted
        self._counted.discard(conversation_id)
        turn = self._chat.guards.pop(conversation_id, None) if mine else None  # its tries at the constraints
        began = self._began.pop(conversation_id, None) if mine else None  # its projects' trees then (21.1)
        if goal is None and mine:  # cleared while its turn ran: the turn still counts
            goal = await self._db.acall(lambda conn: latest_goal(conn, conversation_id))
        if goal is None or not (goal["status"] == "active" or mine):
            return  # no goal, or the user chatted while it waited: not the goal's turn
        goal = await self._count(goal, outcome)
        # its turns, tokens and minutes - said when the goal was paused or cleared meanwhile too
        await self._bus.publish("goal.counted", {"conversation_id": conversation_id, "goal_id": goal["id"]},
                                persist=False)  # fmt: skip
        if goal["status"] != "active":
            return
        if outcome.status == "cancelled" and outcome.limit:  # the goal's own minutes or tokens stopped it (ВО13;
            # the user's word 2026-12-02: «Останавливать»): at its limit - no check of a turn cut in the middle
            await self._checked(goal, "budget", None, {},
                                tr("предел: {limit} — ход остановлен", limit=_limit_words(goal)))  # fmt: skip
            return
        if outcome.status == "cancelled":
            await self._checked(goal, "paused", None, {}, tr("остановлено: ход прерван"))
            return
        if outcome.status == "error" and outcome.subscription is not None:  # the subscription's limit (20.3)
            await self._checked(goal, "paused", None, {}, limit_words(outcome.subscription),
                                subscription=outcome.subscription)  # fmt: skip
            return
        if outcome.status == "error" and not outcome.limited:
            await self._checked(goal, "blocked", None, {}, tr("ход не удался: {error}", error=outcome.detail))
            return
        if goal["investigating"]:  # the investigator's turn (11.4): nothing could change, nothing is run
            await self._db.acall(lambda conn: conn.execute("UPDATE goals SET investigating = 0 WHERE id = ?",
                                                           (goal["id"],)))  # fmt: skip
            last = await self._db.acall(lambda conn: checks(conn, goal["id"], 1))
            found = _found_of(last[0]) if last else {"results": [], "verdict": None}
            await self._go_on({**goal, "investigating": 0}, None, found, head=INVESTIGATED, route="investigated",
                              detail=tr("причину искали — дальше правка"), kept={})  # fmt: skip
            return
        if turn is not None and len(turn.refused) >= guard.TRIES:
            tried = "; ".join(dict.fromkeys(r.split("«", 1)[-1].split("»", 1)[0] for r in turn.refused))
            said = tr("{n} попытки нарушить ограничения за ход: {rules}", n=len(turn.refused), rules=tried)
            await self._checked(goal, "blocked", None, {}, said + tr(ASK_PERSON))
            return
        await self._check_turn(conversation_id, goal, check, began)

    async def _recheck(self, conversation_id: str, goal: dict[str, Any]) -> None:
        """(Problem 156, Ф5) The check of the goal's last turn, again: the last hub's stop cut it short (П5), and the
        goal got a new turn after the restart - one of its limit spent on work already done. As `turn_ended`, under
        the chat's lock: a turn asked for meanwhile begins when this is through. What the turn changed is not known
        now - its projects' trees at its start were in the last hub's memory."""
        lock = self._locks.setdefault(conversation_id, asyncio.Lock())
        async with lock:
            check = self._checking[conversation_id] = _Check()
            try:
                await self._check_turn(conversation_id, goal, check, None)
            except asyncio.CancelledError:
                check.then = None  # the hub stops: nothing begins now
                raise
            finally:
                self._checking.pop(conversation_id, None)
                if check.then is not None and not self._chat.stopping:
                    await check.then()

    async def _check_turn(self, conversation_id: str, goal: dict[str, Any], check: _Check,
                          began: dict[str, str] | None) -> None:  # fmt: skip
        """A turn's check and the way on (`_turn_ended`; `_recheck` after a restart). `began`: the turn's projects'
        trees at its start - None when not known."""
        if lost := await self._no_copy(conversation_id):  # the copy is gone meanwhile: no check in the project itself
            await self._checked(goal, "blocked", None, {}, lost)
            return
        # from here «Пауза», «Снять» and «Стоп» stop the check (`_stop_check`); one of them that came a moment
        # before - since the turn was counted - is seen by the look right after: no command runs for it (ВО5)
        check.runs = True
        if not await self._at_work(goal["id"]):
            return
        await self._bus.publish("goal.checking", {"conversation_id": conversation_id, "goal_id": goal["id"]},
                                persist=False)  # fmt: skip
        changed = await self._changed(conversation_id, began or {})  # before the checks' commands run
        checking = time.monotonic()
        results = await self.run_checks(goal)
        check.commands = False
        if check.stopped:  # its commands were ended (ВО5): nothing to look at, nothing for the judge, no stage done
            found: dict[str, Any] = {"results": results, "verdict": None}
        else:
            found = await self.contour(goal, results)
        if self._chat.stopping:
            # («доделки» П5) a check that ends while the hub stops - its command cut short or ended as the hub closed,
            # those after it not run - gives no verdict, as a task's after A5: no check kept, the goal's status and
            # minutes as they were. The goal goes on after the restart (`start`: this turn's check again, Ф5)
            log.info("goal %s: its check ended while the hub stops: no verdict, it goes on after the restart",
                     goal["id"])  # fmt: skip
            return
        found["turn_files"] = changed
        if not check.stopped and (stage := await self._stage(goal, found)) is not None:  # «STAGE DONE» (11.5)
            found["stage"] = stage
        # the check's own time is the goal's too (ВО13): its commands - up to ten, five minutes each - and its judge,
        # not the judge's wait for the card or for the person's local turn (ВО101)
        took = round(max(time.monotonic() - checking - found.pop("waited_s", 0.0), 0.0), 3)
        await self._db.acall(lambda conn: conn.execute(
            "UPDATE goals SET seconds_used = seconds_used + ? WHERE id = ?", (took, goal["id"])))  # fmt: skip
        goal = await self._db.acall(lambda conn: get_goal(conn, goal["id"]))  # the judge's use counted
        if check.stopped or goal["status"] != "active":
            # «Пауза», «Снять» or «Стоп» came while it ran (ВО5): what the check found is kept - as a check that
            # stopped the goal, the one such way a check's row may name (migration 041), with the person's word as
            # its detail -, the goal's status stays theirs, and no next turn begins from here
            await self._record(goal, "paused", found["verdict"], found, goal["detail"])
            return
        verdict = found["verdict"]
        if verdict == "ACHIEVED":
            await self._checked(goal, "achieved", "ACHIEVED", found, found["detail"])
            return
        if found.get("blocked"):
            await self._checked(goal, "blocked", verdict, found, found["blocked"])
            return
        if verdict == "REGRESSED" and await self._regressed_before(goal):
            await self._checked(goal, "blocked", verdict, found, tr(REGRESSED_AGAIN) + tr(ASK_PERSON))
            return
        # going round in circles (11.4): the judge's words differ each time - not part of the fingerprint
        extra = _problems(found)
        mark = (guard.fingerprint(found["results"], extra), guard.failing(found["results"], extra))
        history = await self._history(goal)
        edited, edits = guard.thrashing(history, mark[1], found["turn_files"])
        accepted = (found.get("stage") or {}).get("accepted")  # a stage done is progress (19.1)
        loop = None if accepted else guard.signal(history, mark[0], mark[1], edits, edited)
        if loop is not None and loop[0] == "blocked":
            if await self._back(goal, verdict, found, mark, loop[1]):  # a dead end: a checkpoint (11.6)
                return
            await self._checked(goal, "blocked", verdict, found, loop[1] + tr(ASK_PERSON), mark)
            return
        await self._go_on(goal, verdict, found, mark=mark, investigate=loop[1] if loop else "")

    async def _stage(self, goal: dict[str, Any], found: dict[str, Any]) -> dict[str, Any] | None:
        """The worker said «STAGE DONE» this turn (11.5): the stage at work is done when the hub's own check found
        nothing broken - kept with the worker's line and where its turns end. {kind: stage, n, accepted, why}."""
        current = next((m for m in goal["milestones"] if m["status"] == "pending"), None)
        if current is None:
            return None

        def said(conn):
            rows = conn.execute("SELECT seq, role, content FROM messages WHERE conversation_id = ? ORDER BY seq DESC"
                                " LIMIT 400", (goal["conversation_id"],)).fetchall()  # fmt: skip
            for row in rows:  # the newest first: this turn's last word, back to the note that opened the turn
                content = json.loads(row["content"])
                if row["role"] == "user" and any(b.get("hub") for b in content):
                    return None  # the turn ended with no word of its own: an older line is not this turn's
                if row["role"] == "assistant":
                    text = "\n".join(b.get("text", "") for b in content if b.get("type") == "text")
                    claims = list(STAGE_DONE.finditer(text))
                    return (claims[-1]["said"], rows[0]["seq"]) if claims else None
            return None

        claim = await self._db.acall(said)
        if claim is None:
            return None
        problems = _problems(found)
        if found.get("verdict") == "REGRESSED" or problems:
            why = problems[0] if problems else "something that worked was lost (tests or constraints)"
            return {"kind": "stage", "n": current["n"], "accepted": False, "why": why}
        summary = clean(" ".join(claim[0].split()))[:SUMMARY_CHARS]
        await self._db.acall(lambda conn: conn.execute(
            "UPDATE goal_milestones SET status = 'done', summary = ?, turn = ?, closed_seq = ?, done_at = ?"
            " WHERE goal_id = ? AND n = ?",
            (summary, goal["turns_used"], claim[1], utc_now(), goal["id"], current["n"])))  # fmt: skip
        await self._checkpoint(goal, f"stage-{current['n']}")  # where it stands: a checkpoint (11.6)
        return {"kind": "stage", "n": current["n"], "accepted": True, "why": ""}

    async def _point(self, goal: dict[str, Any]) -> tuple[str, list[tuple[Any, str, dict]]] | None:
        """The checkpoint a dead end goes back to, and what going back would do in each of its projects - None when
        there is none, or nothing would change. With a stage accepted it is the last such stage's: the floor (ВО8) -
        an older one would take an accepted stage's files away while the stage stays done, so the floor is gone back
        to again, and where it has no checkpoint nothing is gone back to. Before any stage: the goal's start, once."""

        def read(conn):
            floor = conn.execute("SELECT max(n) FROM goal_milestones WHERE goal_id = ? AND status = 'done'",
                                 (goal["id"],)).fetchone()[0]  # fmt: skip
            name, again = (f"stage-{floor}", 1) if floor else ("start", 0)
            return name, conn.execute(
                "SELECT name, project_id, commit_id, tree FROM goal_checkpoints WHERE goal_id = ? AND name = ? AND"
                " (rolled_back = 0 OR ?)", (goal["id"], name, again)).fetchall()  # fmt: skip

        name, rows = await self._db.acall(read)
        if not rows:
            return None
        roots = {p.id: p for p in await self._chat.tool_projects(goal["conversation_id"])}
        found = []
        for row in rows:
            if row["project_id"] in roots:
                project = roots[row["project_id"]]
                try:
                    tree = row["tree"]
                    if self._copy(project.root):  # a copy: what the user applied since stays (19.3)
                        base = await asyncio.to_thread(sandbox.base_of, project.root, goal["conversation_id"])
                        tree = await asyncio.to_thread(checkpoints.keeping_applied, project.root, row["commit_id"],
                                                       base)  # fmt: skip
                    planned = await asyncio.to_thread(checkpoints.plan, project.root, tree)
                except (judge.JudgeError, sandbox.SandboxError) as exc:
                    log.warning("goal %s: no way back to %s in %s: %s", goal["id"], name, project.name, exc)
                    continue
                if planned["restore"] or planned["delete"]:
                    found.append((project, tree, planned))
        return (name, found) if found else None

    @staticmethod
    def _files(found: list[tuple[Any, str, dict]]) -> str:
        """What going back does, in a line: «proj: a.py, b.py - back; c.txt - removed»."""
        parts = []
        for project, _tree, planned in found:
            said = []
            if planned["restore"]:
                said.append(", ".join(planned["restore"][:10]) + (" …" if len(planned["restore"]) > 10 else "")
                            + " — " + tr("как были"))  # fmt: skip
            if planned["delete"]:
                said.append(", ".join(planned["delete"][:10]) + (" …" if len(planned["delete"]) > 10 else "")
                            + " — " + tr("удалить"))  # fmt: skip
            parts.append(f"{project.name}: " + "; ".join(said))
        return "\n".join(parts)

    @staticmethod
    def _refused(error: Exception) -> str:
        """Why a file was not put back, in the user's words (ВО10): Windows refuses one another program holds, and
        one closed for writing, the same way; anything else in the system's own words."""
        if isinstance(error, PermissionError):
            return tr("занят другой программой или закрыт от записи")
        return str(getattr(error, "strerror", None) or error)

    async def _back(self, goal: dict[str, Any], verdict: str | None, found: dict[str, Any],
                    mark: tuple[str | None, int], why: str) -> bool:  # fmt: skip
        """A dead end (11.6): back to the last checkpoint - in «Песочница» at once, in the project after a card (the
        goal waits meanwhile). False when there is none to go back to: the goal waits for the human as before. At
        once only where every folder to put back is a copy of the hub's (ВО6): the project itself is asked about."""
        point = await self._point(goal)
        if point is None:
            return False
        name, plans = point
        label = point_words(name)[0]
        if all(self._copy(project.root) for project, _tree, _planned in plans):  # the copies' files: nobody's work
            await self._go_back(goal, name, plans, why, verdict=verdict, found=found, mark=mark)
            return True
        offer = tr(" — или откатить файлы к точке «{point}»: ответ — в карточке подтверждения", point=label)
        if not await self._checked(goal, "blocked", verdict, found, why + offer, mark):
            return True  # paused or cleared a moment ago (ВО5): no card for a goal that does not wait for it
        paths = [str(project.root / p) for project, _tree, planned in plans
                 for p in planned["restore"] + planned["delete"]]  # fmt: skip
        data = {"checkpoint": label, "goal": goal["objective"], "files": self._files(plans), "why": why,
                "paths": paths}  # the editor's unsaved files among them: the card says so (19.6)  # fmt: skip

        async def ask() -> None:
            decision = await self._chat.approvals.ask(ROLLBACK, data, conversation_id=goal["conversation_id"],
                                                      cover=False)  # fmt: skip
            if decision.allow and (current := await self._status(goal, "active", "", over=("blocked",))) is not None:
                await self._go_back(current, name, plans, why)

        if self._chat.approvals is not None:
            self._offers[goal["id"]] = asyncio.create_task(ask())
            self._offers[goal["id"]].add_done_callback(lambda t, g=goal["id"]: self._offers.pop(g, None))
        return True

    async def _go_back(self, goal: dict[str, Any], name: str, plans: list[tuple[Any, str, dict]], why: str, *,
                       verdict: str | None = None, found: dict[str, Any] | None = None,
                       mark: tuple[str | None, int] = (None, 0)) -> None:  # fmt: skip
        """The files back at checkpoint `name`, the check kept, and the next turn told to go another way. A way back
        that did not get through (ВО10) - a file another program holds, one git could not give - is not called done:
        the check says which files were not put back and which were, the goal waits for the person, and the
        checkpoint stays to go back to."""
        done, held = [], []
        for project, tree, _planned in plans:
            try:
                done.append((project, tree, await asyncio.to_thread(checkpoints.restore, project.root, tree)))
            except checkpoints.RestoreError as exc:
                log.warning("goal %s: going back to %s in %s stopped: %s", goal["id"], name, project.name, exc)
                names = [f"{path} ({self._refused(error)})" for path, error in exc.failed[:10]]
                held.append(f"{project.name}: " + ", ".join(names) + (" …" if len(exc.failed) > 10 else ""))
                if exc.done["restore"] or exc.done["delete"]:
                    done.append((project, tree, exc.done))
            except (judge.JudgeError, OSError) as exc:  # before anything was written there
                log.warning("goal %s: going back to %s in %s failed: %s", goal["id"], name, project.name, exc)
                held.append(f"{project.name}: {exc}")
        label, said = point_words(name)
        files = self._files(done)
        if held:
            detail = tr("{why}; откат к точке «{point}» не получился: {held}", why=why, point=label,
                        held="; ".join(held))  # fmt: skip
            if files:
                detail += tr("; возвращено: {files}", files=files.replace("\n", "; "))
            await self._checked(goal, "blocked", verdict, found or {}, detail, mark)
            return
        await self._db.acall(lambda conn: conn.execute(
            "UPDATE goal_checkpoints SET rolled_back = 1 WHERE goal_id = ? AND name = ?",
            (goal["id"], name)))  # fmt: skip
        detail = tr("файлы возвращены к точке «{point}»: {files}", point=label, files=files)
        await self._checked(goal, "rolled_back", verdict, found or {}, detail, mark)
        current = await self._db.acall(lambda conn: get_goal(conn, goal["id"]))
        await self._turn(current, rolled_back_note(current, said, why, files.replace("\n", "; ")), hard="another_way")

    async def set_milestones(self, conversation_id: str, titles: list[str], *, by: str) -> dict[str, Any]:
        """The user's stages in place of those not done yet (11.5); the next note tells the worker."""
        goal = await self._open(conversation_id)
        done = [m for m in goal["milestones"] if m["status"] == "done"]
        found = check_milestones(titles, len(done))

        def write(conn):
            conn.execute("DELETE FROM goal_milestones WHERE goal_id = ? AND status = 'pending'", (goal["id"],))
            conn.executemany("INSERT INTO goal_milestones (goal_id, n, title) VALUES (?, ?, ?)",
                             [(goal["id"], len(done) + n, t) for n, t in enumerate(found, 1)])  # fmt: skip
            conn.execute("UPDATE goals SET stages_changed = 1, updated_at = ? WHERE id = ?", (utc_now(), goal["id"]))
            return get_goal(conn, goal["id"])

        changed = await self._db.acall(write)
        await self._bus.publish("goal.status", {"conversation_id": conversation_id, "goal_id": goal["id"],
                                                "status": changed["status"], "detail": changed["detail"],
                                                "goal": changed, "proving": False, "by": by})  # fmt: skip
        return changed

    async def compact(self, conversation_id: str, history: list[MessageRow],
                      share: Callable[[list[MessageRow]], float] | None = None) -> list[MessageRow]:  # fmt: skip
        """The request's history for the open goal of the chat: each stage done as one line (11.5); and once the
        request would take FOLD_AT of the model's room (`share`, hub/chat.py), its turns but the last KEEP_TURNS as
        one line each - in a turn too long by itself, its tool results but the last KEEP_RESULTS as a note (`folded`).
        Where it folds to only moves on, and only when the request is past FOLD_AT again: a fold changes the request
        from there, and the model reads all of it again once (the prompt cache), not at each step."""

        def read(conn):
            goal = goal_of(conn, conversation_id)
            if goal is None:
                return None
            done = [m for m in goal.get("milestones") or [] if m["status"] == "done" and m["closed_seq"]]
            start = conn.execute("SELECT min(seq) FROM messages WHERE conversation_id = ? AND created_at >= ?",
                                 (conversation_id, goal["created_at"])).fetchone()[0]  # fmt: skip
            return goal["id"], done, start, bool(goal["strong_model_id"])

        found = await self._db.acall(read)
        if found is None:
            return history
        goal_id, done, start, keep_plan = found
        numbers = turn_numbers(history, start) if start is not None else {}
        if done:
            history = compacted(history, done, start, keep_plan)
        if share is None or start is None:
            return history
        was = self._folded.get(conversation_id)
        upto = was[1] if was and was[0] == goal_id else 0
        out = folded(history, start, upto, numbers)
        moved = upto
        for _ in range(2):  # the old turns first, then inside the last one
            if share(out) <= FOLD_AT:
                break
            further = fold_point(history, start, moved)
            if further <= moved:
                break
            moved = further
            out = folded(history, start, moved, numbers)
        if moved != upto:
            self._folded[conversation_id] = (goal_id, moved)
            log.info("goal %s: its request was past %d%% of the model's room: folded to message %d, now %d%%",
                     goal_id, FOLD_AT * 100, moved, share(out) * 100)  # fmt: skip
        return out

    async def _go_on(self, goal: dict[str, Any], verdict: str | None, found: dict[str, Any], *,
                     mark: tuple[str | None, int] = (None, 0), investigate: str = "", head: str = "",
                     route: str = "continue", detail: str = "",
                     kept: dict[str, Any] | None = None) -> None:  # fmt: skip
        """The way on when the goal is not met and nothing stops it: parked at the limit, the last turn, an
        investigation (11.4: `investigate` - why), or the next turn - its check kept as `route` with `detail` (after
        an investigation: «investigated», what it keeps - `kept` - empty: nothing was checked)."""
        share = used(goal)
        if goal["last_turn"] or share >= 1.0:
            await self._checked(goal, "budget", verdict, found, tr("предел: {limit}", limit=_limit_words(goal)), mark)
            return
        said, read = await self._words(goal)
        if share >= goal["soft_ratio"]:
            await self._db.acall(lambda conn: conn.execute("UPDATE goals SET last_turn = 1 WHERE id = ?",
                                                           (goal["id"],)))  # fmt: skip
            await self._checked(goal, "last_turn", verdict, found,
                                tr("последний ход: {limit}", limit=_limit_words(goal)), mark)  # fmt: skip
            await self._turn(goal, last_turn_note(goal, found, said), read=read)
            return
        if goal.get("stages_changed"):  # the note says so this once
            await self._db.acall(lambda conn: conn.execute("UPDATE goals SET stages_changed = 0 WHERE id = ?",
                                                           (goal["id"],)))  # fmt: skip
        if investigate:
            await self._db.acall(lambda conn: conn.execute("UPDATE goals SET investigating = 1 WHERE id = ?",
                                                           (goal["id"],)))  # fmt: skip
            await self._checked(goal, "investigate", verdict, found, investigate, mark)
            # what the user wrote is not in this note: it waits, unread, for the turn after the investigation
            await self._turn({**goal, "investigating": 1}, investigation_note(goal, found, investigate),
                             hard="investigate")  # fmt: skip
            return
        await self._checked(goal, route, verdict, found if kept is None else kept, detail, mark)
        hard = "fix" if route == "investigated" else ""  # what the investigation found: the strong model fixes it
        await self._turn(goal, continue_note(goal, found, said, head=head), hard=hard, read=read)

    async def _history(self, goal: dict[str, Any]) -> list[dict[str, Any]]:
        """The checks since the goal last stopped (a block, a limit, a pause: resumed, it starts afresh) or closed a
        stage (19.1), oldest first - what the loop guard reads (11.4)."""
        found = await self._db.acall(lambda conn: checks(conn, goal["id"], 50))
        cuts = [i for i, c in enumerate(found) if guard.afresh(c)]
        return found[cuts[-1] + 1 :] if cuts else found

    async def _trees(self, conversation_id: str) -> dict[str, str]:
        """Each git project's files as a tree now (in «Песочница» - the sandbox's), by project id."""
        trees = {}
        for project in await self._chat.tool_projects(conversation_id):
            if judge.is_git(project.root):
                try:
                    trees[project.id] = await asyncio.to_thread(judge.snapshot, project.root)
                except judge.JudgeError as exc:
                    log.warning("goal of %s: no tree of %s: %s", conversation_id, project.name, exc)
        return trees

    async def _changed(self, conversation_id: str, began: dict[str, str]) -> list[str]:
        """What the turn changed (21.1): each project's tree at its start against now - whoever wrote it, the hub's
        tools, Claude Code or a command. With several projects a file is «<project>/<path>»."""
        projects = await self._chat.tool_projects(conversation_id)
        now = await self._trees(conversation_id) if began else {}
        out = []
        for project in projects:
            if project.id in began and project.id in now:
                try:
                    found = await asyncio.to_thread(judge.tree_changes, project.root, began[project.id],
                                                    now[project.id])  # fmt: skip
                except judge.JudgeError as exc:
                    log.warning("goal of %s: what %s changed is unknown: %s", conversation_id, project.name, exc)
                    continue
                out += [c["path"] if len(projects) == 1 else f"{project.name}/{c['path']}" for c in found]
        return out

    async def contour(self, goal: dict[str, Any], results: list[dict[str, Any]],
                      bases: dict[str, str] | None = None) -> dict[str, Any]:  # fmt: skip
        """The check after the commands (Q26): what changed since the goal began, the hub's own look at it (syntax,
        tests lost), then - when that is clean - the judge. {verdict, results, extra, feedback, evidence, judge?,
        detail? (achieved), blocked? (why the human is needed)}. `bases`: where each git project's files stood at the
        start, when the caller keeps them (a coordinator's task, 16.3) - else the goal's own, from the database."""
        conversation_id = goal["conversation_id"]
        projects = await self._chat.tool_projects(conversation_id)
        tests_bases, accepted, own = None, "", bases is None
        if bases is None:
            rows = await self._db.acall(
                lambda conn: conn.execute(
                    "SELECT project_id, tree, tests_tree FROM goal_baselines WHERE goal_id = ?", (goal["id"],)
                ).fetchall()
            )
            bases = {r[0]: r[1] for r in rows}
            accepted = goal.get("tests_accepted_at") or ""  # ВО14: the tests are counted from what the user accepted
            if accepted:
                tests_bases = {r[0]: r[2] for r in rows if r[2]}
        try:
            evidence = await self._judge.evidence(conversation_id, projects, bases, goal["created_at"],
                                                  tests_bases=tests_bases, tests_since=accepted)  # fmt: skip
        except Exception as exc:  # what changed is unknown: the commands still count
            log.exception("goal %s: the changes could not be read", goal["id"])
            evidence = judge.Evidence(notes=[f"the changes could not be read: {exc}"])
        found: dict[str, Any] = {"results": results, "extra": evidence.missing(), "feedback": "",
                                 "evidence": evidence.summary(), "tests_lost": evidence.sabotage}  # fmt: skip
        commands_met = all(r["met"] for r in results if r["kind"] == "command")
        semantic = [r for r in results if r["kind"] == "semantic"]
        if evidence.sabotage:  # a green build bought by losing tests (the plan's rule 2): no judge needed
            return {**found, "verdict": "REGRESSED", "feedback": "Tests were removed, skipped or commented out. Put "
                    "them back and make the code pass them instead."}  # fmt: skip
        if not commands_met or evidence.syntax:  # the first contour failed: straight back to the worker
            return {**found, "verdict": "INCOMPLETE"}

        def choose(conn):
            judge_id = goal["judge_model_id"] or judge.role_model(conn)  # the role may be chosen since
            if judge_id == NO_JUDGE:  # the commands alone decide (an exam without a judge, D45)
                judge_id = None
            if judge_id:
                judge.check_model(conn, judge_id, projects)
            local = bool(judge_id) and on_card(store.get_model(conn, judge_id))
            return judge_id, judge.last_words(conn, conversation_id), local

        try:
            judge_id, words, local = await self._db.acall(choose)
        except judge.JudgeError as exc:
            said = tr("проверяющая модель не может проверить: {error}", error=exc)
            return {**found, "verdict": None, "blocked": said}
        if not judge_id:
            if evidence.renamed:  # a test under another name: nobody looks whether it still checks (ВО103)
                tests = "; ".join(evidence.renamed)
                said = (tr("тесты переименованы или переписаны, а проверяющей модели нет: {tests} — посмотрите их сами "
                           "и нажмите «Принять изменения тестов»", tests=tests) if own
                        else tr("тесты переименованы или переписаны, а проверяющей модели нет: {tests} — посмотрите "
                                "их сами", tests=tests))  # fmt: skip
                return {**found, "verdict": "REGRESSED", "tests_lost": evidence.renamed, "blocked": said}
            if semantic:
                nobody = tr("команды прошли, а критерии словами проверить некому: выберите модель для роли «Проверка "
                            "цели» и продолжите — или проверьте сами и снимите цель")  # fmt: skip
                return {**found, "verdict": None, "blocked": nobody}
            return {**found, "verdict": "ACHIEVED", "detail": tr("цель достигнута: все критерии выполнены")}
        if self._chat.stopping:  # («доделки» П5) no judge asked as the hub stops: its caller keeps no verdict then
            return {**found, "verdict": None}
        await self._bus.publish("goal.judging", {"conversation_id": conversation_id, "goal_id": goal["id"],
                                                 "model_id": judge_id}, persist=False)  # fmt: skip
        try:
            began = time.monotonic()
            async with self._chat.card.unattended(local):  # a local judge after the work before it (61.8)
                if local:  # and after the person's own local turn going on now (portion 6)
                    await self._chat.card.after_person(asyncio.Event())
                # no model worked while it waited: not the goal's minutes (the audit of internal errors, ВО101)
                found["waited_s"] = time.monotonic() - began
                said = await self._judge.ask(judge_id, judge.goal_prompt(goal, results, evidence, words),
                                             conversation_id=conversation_id, meta={"goal_id": goal["id"]})  # fmt: skip
        except judge.JudgeError as exc:
            if exc.tokens or exc.cost_usd:  # an answer that was not in the form asked was paid for too (ВО13)
                paid = (exc.tokens, exc.cost_usd, goal["id"])
                await self._db.acall(
                    lambda conn: conn.execute(
                        "UPDATE goals SET tokens_used = tokens_used + ?, cost_usd = cost_usd + ? WHERE id = ?", paid
                    )
                )
            return {**found, "verdict": None, "blocked": tr("проверяющая модель не ответила: {error}", error=exc)}
        await self._db.acall(lambda conn: conn.execute(
            "UPDATE goals SET tokens_used = tokens_used + ?, cost_usd = cost_usd + ? WHERE id = ?",
            (said["tokens"], said["cost_usd"], goal["id"])))  # fmt: skip
        found["judge"] = {k: said[k] for k in ("status", "missing", "feedback", "model_id")}
        found = {**found, "verdict": said["status"], "extra": [*found["extra"], *said["missing"]],
                 "feedback": said["feedback"]}  # fmt: skip
        if said["status"] == "ACHIEVED":
            for r in semantic:
                r["met"] = True
            await self._db.acall(lambda conn: conn.executemany(
                "UPDATE goal_criteria SET verified = 1 WHERE goal_id = ? AND n = ?",
                [(goal["id"], r["n"]) for r in semantic]))  # fmt: skip
            found["detail"] = tr("цель достигнута: проверки прошли, проверяющая модель согласна")
        return found

    async def _regressed_before(self, goal: dict[str, Any]) -> bool:
        last = await self._db.acall(lambda conn: checks(conn, goal["id"], 1))
        return bool(last) and last[0]["verdict"] == "REGRESSED"

    async def _count(self, goal: dict[str, Any], outcome: Outcome) -> dict[str, Any]:
        """What the turn used: a turn, its tokens (not those read from the cache), its money - and its time, less
        what it waited for the human's answer to a card (19.7: the limit is the model's work, not the user's
        absence) and at the video card's gate (ВО101: a video or a trial held it, no model worked)."""
        totals = outcome.totals
        usage = totals.usage if totals is not None else {}  # input_tokens is the whole prompt, the cache inside it
        tokens = spent_tokens(usage)
        until = datetime.now(UTC)
        since = until - timedelta(seconds=outcome.seconds)

        def write(conn):
            asked = conn.execute("SELECT created_at, decided_at FROM approvals WHERE conversation_id = ? AND"
                                 " created_at >= ?", (goal["conversation_id"], _iso(since))).fetchall()  # fmt: skip
            seconds = max(outcome.seconds - waiting([tuple(r) for r in asked], since, until) - outcome.gated, 0.0)
            conn.execute(
                "UPDATE goals SET turns_used = turns_used + ?, tokens_used = tokens_used + ?, seconds_used ="
                " seconds_used + ?, cost_usd = cost_usd + ?, updated_at = ? WHERE id = ?",
                (1 if totals is not None else 0, tokens, round(seconds, 3),
                 totals.cost if totals is not None else 0.0, utc_now(), goal["id"]),
            )  # fmt: skip
            return get_goal(conn, goal["id"])

        return await self._db.acall(write)

    async def run_checks(self, goal: dict[str, Any]) -> list[dict[str, Any]]:
        """The first contour: each command criterion, run in a terminal of its project; met - its exit code. A chat's
        goal's check may be stopped meanwhile (`_stop_check`, ВО5): the command at work is ended, the rest do not
        run, and neither counts as met or failed by its exit code. Once the hub stops («доделки» П5), the rest do not
        run either and nothing is written: the caller keeps no verdict of such a check."""
        projects = {p.id: p for p in await self._chat.tool_projects(goal["conversation_id"])}
        check = self._checking.get(goal["conversation_id"])  # None: a coordinator's task's check (hub/agents.py)
        terminals = self._chat.terminals
        if check is not None and terminals is not None:
            terminals = _Watched(terminals, check)
        results = []
        for c in goal["criteria"]:
            if c["kind"] == "semantic":
                results.append({"n": c["n"], "kind": "semantic", "met": None, "rule": c["rule"]})
                continue
            result = {"n": c["n"], "kind": "command", "command": c["command"], "met": False, "exit_code": None}
            project = projects.get(c["project_id"])
            if project is None:
                results.append({**result, "why": "was not run: its project is no longer attached to the chat"})
                continue
            if (check is not None and check.stopped) or self._chat.stopping:
                results.append({**result, "why": NOT_RUN_STOPPING if self._chat.stopping else NOT_RUN})
                continue
            short = c["command"] if len(c["command"]) <= TITLE_CHARS else c["command"][: TITLE_CHARS - 1] + "…"
            try:
                done = await commands.execute(terminals, project, c["command"], folder=c["path"],
                                              timeout=c["timeout_s"], by="goal",
                                              title=tr("Цель: {command}", command=short))  # fmt: skip
            except Exception as exc:  # a folder gone, a terminal that would not start
                log.warning("goal %s: criterion %s did not run: %s", goal["id"], c["n"], exc)
                results.append({**result, "why": f"did not run: {exc}"})
                continue
            finally:
                if check is not None:
                    check.terminal = ""
            tail = clean("\n".join(done["lines"][-TAIL_LINES:]))
            if check is not None and check.stopped:  # ended by the person's word, not by itself
                results.append({**result, "why": STOPPED, "tail": tail, "terminal": done["terminal"]})
                continue
            if done["status"] == "asked":  # stopped already (hub/commands.py): nobody answers a check
                results.append({**result, "why": f"stopped: it waited for an answer ({done['question']})",
                                "tail": tail, "terminal": done["terminal"]})  # fmt: skip
                continue
            if done["status"] == "running":  # a check that hangs is a failed check: it does not go on
                with contextlib.suppress(Exception):
                    await self._chat.terminals.kill(done["terminal"])
                results.append({**result, "why": f"did not end within {done['timeout']} s", "tail": tail,
                                "terminal": done["terminal"]})  # fmt: skip
                continue
            met = done["exit_code"] == c["expected_exit_code"]
            why = "" if met else f"ended with exit code {done['exit_code']} (expected {c['expected_exit_code']})"
            results.append({**result, "met": met, "exit_code": done["exit_code"], "why": why,
                            "tail": "" if met else tail, "terminal": done["terminal"]})  # fmt: skip
        if self._chat.stopping:  # a cut check's criteria stay as the last whole check left them
            return results
        await self._db.acall(lambda conn: conn.executemany(
            "UPDATE goal_criteria SET verified = ? WHERE goal_id = ? AND n = ?",
            [(1 if r["met"] else 0, goal["id"], r["n"]) for r in results]))  # fmt: skip
        return results

    async def _checked(self, goal: dict[str, Any], route: str, verdict: str | None, found: dict[str, Any],
                       detail: str, mark: tuple[str | None, int] = (None, 0), *,
                       subscription: float | None = None) -> bool:  # fmt: skip
        """The check is kept (`_record`), and the goal takes the way it found. A way that changes the goal's status
        is taken only while the goal is still at work (ВО5): «Пауза» or «Снять» pressed a moment ago stands - False
        then. `subscription`: it waits for Claude Code's limit (20.3)."""
        await self._record(goal, route, verdict, found, detail, mark)
        status = {"achieved": "achieved", "blocked": "blocked", "budget": "budget", "paused": "paused"}.get(route)
        if status is None:
            return True
        return await self._status(goal, status, detail, over=("active",), ended=status == "achieved",
                                  subscription=subscription) is not None  # fmt: skip

    async def _record(self, goal: dict[str, Any], route: str, verdict: str | None, found: dict[str, Any],
                      detail: str, mark: tuple[str | None, int] = (None, 0)) -> None:  # fmt: skip
        """The check is appended (D14) and told; the goal's status is not touched. `found` (from contour): the
        criteria's results, what else is missing, the judge's word, what changed - kept with the check."""
        criteria = found.get("results") or []
        missing = [line[2:] for line in missing_text(criteria, found.get("extra")).splitlines()
                   if line.startswith("- ")]  # fmt: skip
        results = [*criteria, {"kind": "found", "extra": found.get("extra") or [], "feedback": found.get("feedback")
                               or ""}]  # fmt: skip
        if found.get("evidence"):
            results.append({"kind": "changes", "projects": found["evidence"]})
        if found.get("judge"):
            results.append({"kind": "judge", **found["judge"]})
        if found.get("turn_files") is not None:  # what the turn changed: the third signal reads it later (21.1)
            results.append({"kind": "turn", "files": found["turn_files"]})
        if found.get("stage"):
            results.append(found["stage"])
        if found.get("tests_lost"):  # what «Принять изменения тестов» would accept (ВО14)
            results.append({"kind": "tests", "lost": found["tests_lost"]})

        def write(conn):
            cur = conn.execute(
                "INSERT INTO goal_checks (goal_id, turn, route, verdict, results, missing, detail, fingerprint,"
                " failing) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (goal["id"], goal["turns_used"], route, verdict, json.dumps(results, ensure_ascii=False),
                 json.dumps(missing, ensure_ascii=False), detail, *mark),
            )  # fmt: skip
            return checks(conn, goal["id"], 1)[0] if cur.lastrowid else None

        check = await self._db.acall(write)
        going = self._checking.get(goal["conversation_id"])
        if going is not None and going.task is asyncio.current_task():
            going.runs = False  # checked: the window reads it so from here on
        await self._bus.publish("goal.check", {"conversation_id": goal["conversation_id"], "goal_id": goal["id"],
                                               "check": check})  # fmt: skip

    async def _words(self, goal: dict[str, Any]) -> tuple[list[str], list[int]]:
        """What the user wrote to the goal and the worker has not read: the words for the next turn's note, and
        their rows. They are marked read when the turn with that note has begun (`_begin_turn`), not here (ВО11): a
        turn that does not start - a budget, the cloud's refusal, a model gone, a busy chat, a turn waiting for the
        card taken off by a pause - leaves them waiting, shown so in the window, for the next note."""
        rows = await self._db.acall(lambda conn: steering(conn, goal["id"]))
        return [r["text"] for r in rows], [r["id"] for r in rows]

    async def _next(self, goal: dict[str, Any], *, head: str) -> None:
        """The next turn after a pause, a block or a restart: from the last check, with what the user added."""
        last = await self._db.acall(lambda conn: checks(conn, goal["id"], 1))
        said, read = await self._words(goal)
        if not goal["turns_used"]:  # it never got through a turn: the contract again
            note, hard = start_note(goal, head=head, said=said), "plan"
        elif goal["investigating"] and last:  # it was to investigate (11.4): it still is - the words wait for the
            # turn after it, unread
            note, hard, read = investigation_note(goal, _found_of(last[0]), last[0]["detail"]), "investigate", []
        else:  # the fix after an investigation, another way after going back: still the strong model's (11.7)
            note = continue_note(goal, _found_of(last[0]) if last else {"results": []}, said, head=head)
            hard = {"investigated": "fix", "rolled_back": "another_way"}.get(last[0]["route"] if last else "", "")
        await self._turn(goal, note, hard=hard, read=read)

    async def _turn(self, goal: dict[str, Any], note: str, *, hard: str = "", read: list[int] | None = None) -> None:
        """Starts the goal's next turn - the strong model's when it is a `hard` one and the contract names one
        (11.7); one that cannot start stops the goal for the human (why - in its detail). A turn on a local model
        takes the card's queue of work without the person (61.8): free - at once; else it waits there apart, and
        whoever asked goes on - the goal's one waiting turn (ВО9): asked for again, the newer takes its place.
        `read`: the rows of the user's words the note holds (`_words`)."""
        conversation_id = goal["conversation_id"]
        self._asked.add(goal["id"])  # this hub's from now on: its start does not go on with it as the last hub's (ВО68)
        if not await self._at_work(goal["id"]):  # paused or cleared a moment ago (ВО5): the caller's copy is older
            return
        if conversation_id in self._chat.busy:  # the user is chatting: their turn hands over when it ends
            return
        if self._left(goal, note, hard, read):
            return
        model_id = worker(goal, hard)[0]
        laned = False
        if await self._db.acall(lambda conn: on_card(store.get_model(conn, model_id))):
            lane = self._chat.card.lane
            if lane.locked():
                log.info("goal %s waits for the card: other work without the person is on it", goal["id"])
                await self._bus.publish("goal.waiting", {"conversation_id": conversation_id, "goal_id": goal["id"],
                                                         "why": "card"}, persist=False)  # fmt: skip
                self._unqueue(goal["id"])
                waiting = self._later[goal["id"]] = asyncio.create_task(
                    self._turn_later(goal["id"], note, hard, read or []))  # fmt: skip
                waiting.add_done_callback(lambda done: self._later.pop(goal["id"], None)
                                          if self._later.get(goal["id"]) is done else None)  # fmt: skip
                waiting.add_done_callback(log_task_exception)
                return
            await lane.acquire()  # free: taken at once - no await in between
            self._laned.add(conversation_id)
            laned = True
        await self._begin_turn(goal, note, hard, read or [], laned)

    async def _turn_later(self, goal_id: str, note: str, hard: str, read: list[int]) -> None:
        """A goal's turn whose place in the card's queue has come (61.8): it starts if the goal still works, the
        user is not chatting there now, and the end of the chat's last turn is not being worked through."""
        lane = self._chat.card.lane
        await lane.acquire()
        if self._later.get(goal_id) is asyncio.current_task():
            # it waits no more, and is not taken off as a waiting one: «Пауза» from here on is seen by the turn's
            # own last look at the goal (`_begin_turn`)
            del self._later[goal_id]
        try:
            goal = await self._db.acall(lambda conn: get_goal(conn, goal_id))
        except BaseException:
            lane.release()
            raise
        conversation_id = goal["conversation_id"]
        if goal["status"] != "active" or conversation_id in self._chat.busy or self._left(goal, note, hard, read):
            lane.release()
            return
        self._laned.add(conversation_id)
        await self._begin_turn(goal, note, hard, read, True)

    def _unqueue(self, goal_id: str) -> None:
        """The goal's turn that waits for the card, if there is one, waits no more (ВО9): «Пауза», «Снять» - or a
        turn asked for in its place. The person's words its note held stay unread, for the next note (ВО11)."""
        if (waiting := self._later.pop(goal_id, None)) is not None:
            waiting.cancel()

    def _beside(self, conversation_id: str) -> _Check | None:
        """The end of the chat's last turn, when another task works through it now (`turn_ended`: what the turn
        used, its check, the way on) - None when nobody does, or this very task. No turn of the goal begins beside
        it (ВО9): the turn's marks - its count, its guard, its trees - are the chat's, one turn's at a time, and the
        check would be kept under the wrong turn."""
        check = self._checking.get(conversation_id)
        return None if check is None or check.task is asyncio.current_task() else check

    def _left(self, goal: dict[str, Any], note: str, hard: str, read: list[int] | None) -> bool:
        """Whether the turn is left for later: the end of the chat's last turn is worked through now (`_beside`).
        It begins when that is over (`turn_ended`) - if the goal still works then and that end has begun no turn
        itself: `_turn` looks again. Asked for twice meanwhile, the last one stays."""
        check = self._beside(goal["conversation_id"])
        if check is None:
            return False
        check.then = lambda: self._turn(goal, note, hard=hard, read=read)
        return True

    def _free_lane(self, conversation_id: str) -> None:
        if conversation_id in self._laned:
            self._laned.discard(conversation_id)
            self._chat.card.lane.release()

    async def _at_work(self, goal_id: str) -> bool:
        """Whether the goal is at work - as the database says now, not a copy read before: «Пауза» and «Снять» come
        at any moment (ВО5)."""
        row = await self._db.acall(lambda conn: conn.execute("SELECT status FROM goals WHERE id = ?",
                                                             (goal_id,)).fetchone())  # fmt: skip
        return row is not None and row[0] == "active"

    async def _minutes(self, goal: dict[str, Any]) -> None:
        """The watch on a goal's turn (ВО13; the user's word 2026-12-02: «Останавливать»): when the goal's minutes
        run out while the turn goes on, the turn is stopped as by «Стоп» - the goal then stands at its limit
        (`_turn_ended`). The minutes are the model's work, as `_count` counts them: what the turn waited for the
        human's answer to a card is not in them (19.7), nor its wait at the video card's gate (ВО101). It looks again
        every few seconds at most - a card may have waited meanwhile - and ends with the turn: the chat cancels it then
        (`ChatService.watch`)."""
        conversation_id = goal["conversation_id"]
        left = goal["max_seconds"] - goal["seconds_used"]
        began, gated = datetime.now(UTC), self._chat.gated(conversation_id)
        while conversation_id in self._chat.busy and not self._chat.stopping:
            now = datetime.now(UTC)
            asked = await self._db.acall(lambda conn: conn.execute(
                "SELECT created_at, decided_at FROM approvals WHERE conversation_id = ? AND created_at >= ?",
                (conversation_id, _iso(began))).fetchall())  # fmt: skip
            worked = (now - began).total_seconds() - waiting([tuple(r) for r in asked], began, now)
            worked -= self._chat.gated(conversation_id) - gated
            if worked >= left:
                if self._chat.stop_at_limit(conversation_id, "time"):
                    log.info("goal %s: its minutes ran out in the middle of its turn: the turn is stopped", goal["id"])
                return
            await asyncio.sleep(min(left - worked, MINUTES_LOOK_S))

    async def _begin_turn(self, goal: dict[str, Any], note: str, hard: str, read: list[int], laned: bool) -> None:
        """The turn itself (`_turn`): it ends in `turn_ended`, which lets the card's queue go on; one that does not
        start lets it go here - `laned`: this turn took the queue (another turn of the chat may hold it: not this
        one's to let go). Once it has begun, the user's words its note holds (`read`) are read (ВО11)."""
        conversation_id = goal["conversation_id"]
        model_id, why = worker(goal, hard)
        text = note
        if why == "plan":
            end = note.rfind("</goal_loop>")
            text = f"{note[:end]}{PLAN_LINE}\n{note[end:]}"
        mark = {"model_id": model_id, "why": why} if goal.get("strong_model_id") else None  # seen in the feed (D11)
        marked = False  # the chat's marks of a goal's running turn are this turn's
        try:
            if lost := await self._no_copy(conversation_id):  # no turn in the project itself (ВО6): for the human
                if laned:
                    self._free_lane(conversation_id)
                await self._status(goal, "blocked", lost, over=("active",))
                return
            if not goal["turns_used"]:  # a project with no starting point yet: its copy was made only now
                await self._baselines(goal)
            began = await self._trees(conversation_id)  # what the turn changes: from here
            # The last look - nothing is awaited between it and the chat's taking the turn (`go_on`). The turn does
            # not begin when the goal was paused or cleared while it got ready (ВО5), nor when the chat has a turn
            # now or its last one's end is being worked through (ВО9): the marks below are the chat's - a second
            # turn would take them from the first, and its failing to start would take them away
            if (not await self._at_work(goal["id"]) or conversation_id in self._chat.busy
                    or self._left(goal, note, hard, read)):  # fmt: skip
                if laned:
                    self._free_lane(conversation_id)
                return
            self._began[conversation_id] = began
            self._counted.add(conversation_id)
            # what the chat asks at each tool call of this turn (11.4): the constraints, whether it investigates
            self._chat.guards[conversation_id] = guard.TurnGuard(guard.rules(goal["constraints"]),
                                                                 bool(goal["investigating"]))  # fmt: skip
            marked = True
            # the turn has what the goal has left (ВО13): its tokens - looked at between two steps, by the chat;
            # its minutes - by the watch below, which stops the turn where it is
            left = max(goal["max_tokens"] - goal["tokens_used"], 1)
            await self._chat.go_on(conversation_id, model_id, text, effort=goal["effort"],
                                   limits=Limits(max_steps=TURN_STEPS, max_tokens=left), mark=mark)  # fmt: skip
            watch = asyncio.create_task(self._minutes(goal))
            watch.add_done_callback(log_task_exception)
            self._chat.watch(conversation_id, watch)  # it ends with the turn, whatever ends it
            if read:  # the note is the worker's now. Only rows still unread: a note made of the same words before
                # this one (the turn that waited for the card when this one was asked for) may have marked them
                now = utc_now()
                await self._db.acall(lambda conn: conn.executemany(
                    "UPDATE goal_steering SET taken_at = ? WHERE id = ? AND taken_at IS NULL",
                    [(now, row) for row in read]))  # fmt: skip
            await self._bus.publish("goal.turn", {"conversation_id": conversation_id, "goal_id": goal["id"],
                                                  "turn": goal["turns_used"] + 1, "model_id": model_id},
                                    persist=False)  # fmt: skip  # the window: which turn is at work now
        except GatewayError as exc:
            if laned:
                self._free_lane(conversation_id)
            if marked:
                self._counted.discard(conversation_id)
                self._chat.guards.pop(conversation_id, None)
                self._began.pop(conversation_id, None)
            if conversation_id in self._chat.busy or self._chat.stopping:  # the hub stops: at work after the restart
                return
            await self._status(goal, "blocked", tr("следующий ход не начался: {error}", error=exc), over=("active",))
        except BaseException:
            if laned:
                self._free_lane(conversation_id)
            raise

"""Why a coordinator's task ended as it did - the hub's own phrases, said twice (63.4г; DirectorIssues, problem 54).

The hub writes a task's `detail` in English: the coordinator's model reads it on its board (hub/agents.py, `board`).
The window showed the same text under the task's status - English words in a Russian window. The phrases the hub
itself makes are named here once: the hub fills them (`str.format`), the window finds them in a detail again and
says them in its own language (`shown`). What a model, a check's command or a program said inside a phrase - a
criterion's line, an error's text - stays as it was said: it is theirs, not the hub's.
"""

from __future__ import annotations

import re
import string
from functools import cache

from .i18n import N_, tr

# --- the hub's phrases, as the coordinator's model reads them ---  # i18n: keep
NOT_BEGUN = "the hub restarted before it began"
UNCHECKED = "the hub restarted before the task was checked: nobody checks it now"
CHAT_DELETED = "its chat was deleted"  # a run's end when the user deleted its chat
AGENT_GONE = "its agent «{agent}» is gone"
SANDBOX = "its sandbox could not start from what the tasks it waited for left: {error}"
LIMIT = "the check did not pass, and {limit}"
NO_PASS = "the check did not pass"
NOT_PASSED = "not passed after {rounds} rounds: {short}"
RUN_FAILED = "its run failed, and its check did not pass: {short}"
RUN_FAILED_WHY = "its run failed ({failed}), and its check did not pass: {short}"
STEP_LIMIT = "the step limit ({steps}) was reached"
BUDGET = "the task's budget (${budget}) was reached at ${spent}"
TIME_LIMIT = "the task's time limit was reached; give it more time or a narrower task"
INTERNAL = "internal error"
# a task skipped for the ones it waited for: «a failed; b was skipped» - each by its status
MISSED = {"failed": "failed", "skipped": "was skipped", "cancelled": "was cancelled", "escalated": "needs a person"}

# --- the same, as the window says them ---
PHRASES: tuple[tuple[str, str], ...] = (
    (NOT_BEGUN, N_("хаб перезапустился раньше, чем задача началась")),
    (UNCHECKED, N_("хаб перезапустился до проверки задачи: теперь её никто не проверит")),
    (CHAT_DELETED, N_("её чат удалён")),
    (AGENT_GONE, N_("её агент «{agent}» удалён")),
    (SANDBOX, N_("её копия проекта не собралась из того, что оставили задачи перед ней: {error}")),
    (LIMIT, N_("проверка не пройдена, и {limit}")),
    (NO_PASS, N_("проверка не пройдена")),
    (NOT_PASSED, N_("проверка не пройдена и после {rounds}-го круга: {short}")),
    (RUN_FAILED_WHY, N_("её работа кончилась ошибкой ({failed}), и проверка не пройдена: {short}")),
    (RUN_FAILED, N_("её работа кончилась ошибкой, и проверка не пройдена: {short}")),
    (STEP_LIMIT, N_("предел шагов ({steps}) исчерпан")),
    (BUDGET, N_("бюджет задачи (${budget}) исчерпан на ${spent}")),
    (TIME_LIMIT, N_("время задачи вышло: дайте ей больше времени или задачу поуже")),
    (INTERNAL, N_("внутренняя ошибка хаба")),
    ("INCOMPLETE", N_("не дотянула")),  # a judge's verdict where a check's lines would stand
    ("REGRESSED", N_("сломала то, что работало")),
)
WAITED = {"failed": N_("{task} — не удалась"), "was skipped": N_("{task} — пропущена"),
          "was cancelled": N_("{task} — отменена"), "needs a person": N_("{task} — ждёт человека")}  # fmt: skip
_WAITED = re.compile(rf"(?P<task>[A-Za-z0-9_-]+) (?P<how>{'|'.join(map(re.escape, WAITED))})")
DEPTH = 3  # a phrase within a phrase («the check did not pass, and the step limit…»): so deep, no deeper


def _shape(phrase: str) -> re.Pattern[str]:
    """The whole text of a filled phrase: its words as they are, each field whatever stands there."""
    parts = []
    for words, field, _spec, _conversion in string.Formatter().parse(phrase):
        parts.append(re.escape(words))
        if field:
            parts.append(f"(?P<{field}>.+?)")
    return re.compile("".join(parts), re.DOTALL)


@cache
def _shapes() -> tuple[tuple[re.Pattern[str], str], ...]:
    return tuple((_shape(phrase), words) for phrase, words in PHRASES)


def shown(detail: str, depth: int = DEPTH) -> str:
    """A task's `detail` as the window says it: the hub's own phrase in the window's language, the fields inside it
    looked at the same way (a limit's words inside «проверка не пройдена, и …»); a task skipped for others - each
    of them by its status. A text that is none of the hub's phrases - as it is."""
    detail = detail or ""
    if not detail or depth <= 0:
        return detail
    for shape, words in _shapes():
        if (found := shape.fullmatch(detail)) is not None:
            return tr(words, **{field: shown(value, depth - 1) for field, value in found.groupdict().items()})
    pieces = [_WAITED.fullmatch(piece) for piece in detail.split("; ")]
    if all(pieces):
        return "; ".join(tr(WAITED[piece["how"]], task=piece["task"]) for piece in pieces)
    return detail

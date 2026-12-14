"""(64.5; DirectorIssues, recommendation Т33) How long this computer takes over a film's work, measured as it works:
`note` keeps the seconds of one piece of it, `usual` says what is usual - the median of the last of its kind. The window
says before «Снять всё» and «Собрать ролик» how long they are going to take (Director.wait) - by these, or that nothing
is measured here yet; never by another computer's figures."""

from __future__ import annotations

import sqlite3
import statistics

from .db import utc_now

LATEST = 20  # of one kind are kept: a driver, a setting, another program on the card change them with time


def note(conn: sqlite3.Connection, what: str, seconds: float) -> None:
    if seconds <= 0:
        return
    conn.execute("INSERT INTO paces (what, seconds, made_at) VALUES (?, ?, ?)", (what, round(seconds, 2), utc_now()))
    conn.execute("DELETE FROM paces WHERE what = ? AND id NOT IN (SELECT id FROM paces WHERE what = ? ORDER BY id DESC "
                 "LIMIT ?)", (what, what, LATEST))  # fmt: skip


def usual(conn: sqlite3.Connection, what: str) -> float | None:
    """The median of what was measured of this kind; None - nothing was."""
    found = [row[0] for row in conn.execute("SELECT seconds FROM paces WHERE what = ?", (what,))]
    return statistics.median(found) if found else None

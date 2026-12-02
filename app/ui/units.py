"""Qt's positions in a text against Python's (the audit of internal errors, ВО49). No Qt here.

Qt and QML count a text in UTF-16 units: a character past U+FFFF - a smiley - is two; Python counts characters. A
cursor's position, a selection's ends, a block's position and length are Qt's; a `str` is cut by Python's. Every
place of the window that cuts a text by a position goes through this one pair - `from_utf16` and `to_utf16` for one
position, `Units` for many in one text - so that a smiley above the cursor shifts nothing.
"""

from __future__ import annotations

import re
from bisect import bisect_left

WIDE = re.compile("[\U00010000-\U0010ffff]")  # a character Qt counts twice


class Units:
    """The pair for many positions of one text: where its wide characters are is found once. A position never
    passes the text's ends - QML may report the old cursor of a text just cleared; one between the halves of a
    character is that character's own. Half a character alone (a text cut badly) counts as one on both sides."""

    def __init__(self, text: str):
        self._wide = [m.start() for m in WIDE.finditer(text)]
        self._wide_units = [index + n for n, index in enumerate(self._wide)]
        self._length = len(text)

    def units(self, index: int) -> int:
        """Python's index as Qt's position."""
        index = min(max(index, 0), self._length)
        return index + bisect_left(self._wide, index)

    def index(self, unit: int) -> int:
        """Qt's position as Python's index."""
        unit = max(unit, 0)
        return min(unit - bisect_left(self._wide_units, unit), self._length)


def from_utf16(text: str, position: int) -> int:
    """Qt's position in the text as Python's index."""
    return Units(text).index(position)


def to_utf16(text: str, index: int) -> int:
    """Python's index in the text as Qt's position."""
    return Units(text).units(index)


def length(text: str) -> int:
    """How many units Qt counts in the text."""
    return len(text) + len(WIDE.findall(text))

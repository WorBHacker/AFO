"""Texts that can be written as UTF-8 (the audit of internal errors, ВО56, ВО105): half a smiley - a lone surrogate,
JSON's «\\ud83d», what a client sends when it cuts a string between the two halves - passes JSON's reading and breaks
whatever writes the text out later: an answer, a provider's request. It becomes «?»."""

from __future__ import annotations

import json
from typing import Any


def whole(text: str) -> str:
    """`text` with each lone surrogate made «?»."""
    return text.encode("utf-8", "replace").decode("utf-8")


def whole_json(value: Any) -> Any:
    """A value read from JSON with every text in it - the keys too, at any depth - as `whole` makes it: written out
    and read again, in C, with no Python recursion over a deep body. The value itself when nothing needed mending."""
    text = json.dumps(value, ensure_ascii=False)
    mended = whole(text)
    return value if mended == text else json.loads(mended)

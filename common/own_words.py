"""(68.6) The person's own words for dictation: what the recogniser writes for a word, and how it is to be written -
«эй эф о» → «AFO», a surname, a term. For the hub, which keeps them and changes each phrase it hears
(hub/dictation.py), and for the window, which says at once what is wrong with a word typed (app/ui/voice_view.py).

A word is found only whole - «фор» is never found inside «эйфория» -, whatever the case of its letters, е or ё, a
hyphen or a space between its parts; what is written goes in as the person typed it. Of two that begin alike the
longer is found first, and what was written is not looked at again: with «А → Б» and «Б → В», «А» becomes «Б». The
languages written without spaces (Chinese, Japanese, Thai...) have no word's edge to look at: there a word is found
wherever it stands."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Mapping

from .i18n import tr

LONGEST = 100  # characters in what is heard, in what is written
MOST = 500  # own words at most
# a part of a word that `\w` does not take: the marks on letters - Latin's accents written apart, Arabic's short vowels,
# Devanagari's vowel signs (Hindi is heard too)
INSIDE = r"\ẁ-ًͯ-ٰٟऀ-ॿ"
# the scripts written without spaces between words
UNSPACED = re.compile("[฀-໿က-႟ក-៿぀-ヿ㐀-䶿一-鿿豈-﫿"
                      "ｦ-ﾟ]")  # fmt: skip


class OwnWordsError(ValueError):
    """The message is fit to show."""


def _plain(text: object) -> str:
    return " ".join(unicodedata.normalize("NFC", str(text or "")).split())


def key(heard: object) -> str:
    """What is heard as it is compared: small letters, е for ё, a space for a hyphen, single spaces."""
    return " ".join(_plain(heard).lower().replace("ё", "е").replace("-", " ").split())  # i18n: keep


def checked(words: Iterable[Mapping[str, object]]) -> list[dict[str, str]]:
    """The words as they are kept: spaces made single; of two heard alike the later stays, in its place. A half left
    empty, what is heard with no letter or digit in it, more than LONGEST characters, more than MOST words - refused,
    in words."""
    found: dict[str, dict[str, str]] = {}
    for word in words:
        heard, written = _plain(word.get("heard")), _plain(word.get("written"))
        if not heard or not written:
            raise OwnWordsError(tr("Заполните оба поля: как слышится и как писать"))
        if not re.search(r"[^\W_]", heard):
            raise OwnWordsError(tr("В «{heard}» нет ни буквы, ни цифры", heard=heard))
        if max(len(heard), len(written)) > LONGEST:
            raise OwnWordsError(tr("Слишком длинно: не больше {most} знаков", most=LONGEST))
        found.pop(key(heard), None)
        found[key(heard)] = {"heard": heard, "written": written}
    if len(found) > MOST:
        raise OwnWordsError(tr("Своих слов может быть не больше {most}", most=MOST))
    return list(found.values())


def _pattern(heard: str) -> str:
    """A word as it is looked for (`heard` - its `key`): each letter as it is - е and ё alike -, a space or a hyphen
    between its parts, no letter on either side where its language has spaces."""
    parts = ("".join("[её]" if ch == "е" else re.escape(ch) for ch in part) for part in heard.split())  # i18n: keep
    head = "" if UNSPACED.match(heard[0]) else f"(?<![{INSIDE}])"
    tail = "" if UNSPACED.match(heard[-1]) else f"(?![{INSIDE}])"
    return head + r"(?:\s+|\s*-\s*)".join(parts) + tail


def fix(text: str, words: Iterable[Mapping[str, object]]) -> str:
    """The text heard with the person's own words written their way."""
    kept = sorted(((key(w.get("heard")), str(w.get("written") or "")) for w in words), key=lambda w: -len(w[0]))
    kept = [(heard, written) for heard, written in kept if heard and written]
    if not kept or not text:
        return text
    found = re.compile("|".join(f"({_pattern(heard)})" for heard, _written in kept), re.IGNORECASE)
    return found.sub(lambda match: kept[match.lastindex - 1][1], unicodedata.normalize("NFC", text))

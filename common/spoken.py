"""(64.9; DirectorIssues, problem 276) How long a line is when it is read aloud: a number is as long as its words, not
its figures. «Чашка — 190 рублей» was counted as 19 characters and read as 29; a narrator's lines with hours and prices
did not fit into their film, and nothing said so before it was joined. For the hub and the window."""

from __future__ import annotations

import re

# letters of a number's words, about: Russian's, and English's are as long
ONE, TEEN, TEN, HUNDRED, HUNDREDS, THOUSAND = 5, 12, 9, 3, 8, 6
LONGEST = 6  # figures in a number said whole; a longer one - a phone, an article - is said figure by figure
SIGNS = {"%": 9, "₽": 6, "$": 8, "€": 4, "№": 5}


def _words(number: int) -> list[int]:
    """The lengths of the words a number below a million is said by."""
    said = [*_words(number // 1000), THOUSAND] if number >= 1000 else []
    rest = number % 1000
    if rest >= 100:
        said.append(HUNDRED if rest < 200 else HUNDREDS)
    rest %= 100
    if 10 < rest < 20:
        return [*said, TEEN]
    if rest >= 10:
        said.append(TEN)
    return [*said, ONE] if rest % 10 or not (said or number >= 10) else said


def _number(found: re.Match[str]) -> str:
    figures = found.group()
    words = [ONE] * len(figures) if len(figures) > LONGEST else _words(int(figures))
    return " ".join("x" * length for length in words)


def letters(text: str) -> int:
    """How many characters of words a line is read as."""
    words = re.sub(r"\d+", _number, re.sub(r"(?<=\d):00\b", "", text))  # «9:00» is read «nine»
    return len(words) + sum((length - 1) * words.count(sign) for sign, length in SIGNS.items())

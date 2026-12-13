"""(64.9; DirectorIssues, problem 276) How long a line is when it is read aloud: a number is as long as its words, not
its figures. «Чашка — 190 рублей» was counted as 19 characters and read as 29; a narrator's lines with hours and prices
did not fit into their film, and nothing said so before it was joined. For the hub and the window."""

from __future__ import annotations

import difflib
import re
import unicodedata
from typing import Any

from . import figures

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


# (64.11) A sign of these languages is read as long as so many Russian letters: 4-5 Chinese, 6-7 Japanese, 6-9 Korean,
# 9 Arabic ones a second against 10-16 of Russian's (the stand, 2026-12-13: three voices' models, the quiet around the
# words taken off). Latin letters are as long as Russian's here, though they go a sixth quicker (RATE)
LONGER = (("\u4e00-\u9fff", 2.4), ("\u3040-\u30ff", 1.6), ("\uac00-\ud7a3", 1.75), ("\u0600-\u06ff", 1.15))
# ...and so many letters a second a language has, of Russian's
RATE = {"zh": 0.42, "ja": 0.55, "ko": 0.57, "ar": 0.87, "en": 1.15, "de": 1.15, "es": 1.2, "fr": 1.2, "it": 1.1,
        "pt": 1.2}  # fmt: skip


def rate(language: str) -> float:
    """(64.11) How many characters a second a line of this language is read at, of Russian's."""
    return RATE.get(language, 1.0)


def letters(text: str) -> int:
    """How many characters of words a line is read as - of Russian's: a sign of another script is as many as it is
    read for (LONGER)."""
    words = re.sub(r"\d+", _number, re.sub(r"(?<=\d):00\b", "", text))  # «9:00» is read «nine»
    longer = sum((times - 1) * len(re.findall(f"[{signs}]", words)) for signs, times in LONGER)
    return round(len(words) + longer + sum((length - 1) * words.count(sign) for sign, length in SIGNS.items()))


# (64.10; DirectorIssues, problem 280) Figures written out as they are said in Russian. A voice asked for a tone reads
# figures wrong - «190 рублей» came as «тутьме сто рублей», «до 21:30» as «до двадцати пятий» -, and some voices do with
# no tone (190 as 1900); the same lines written in words are read right (the stand, 2026-12-13). The names of numbers,
# as they stand alone and as «с», «до», «от» ask for them.
_TEENS = ("десять", "одиннадцать", "двенадцать", "тринадцать", "четырнадцать", "пятнадцать",  # i18n: keep
          "шестнадцать", "семнадцать", "восемнадцать", "девятнадцать")  # i18n: keep  # fmt: skip
_ONES = ("ноль", "один", "два", "три", "четыре", "пять", "шесть", "семь", "восемь", "девять", *_TEENS)  # i18n: keep
_ONES_OF = ("ноля", "одного", "двух", "трёх", "четырёх", "пяти", "шести", "семи", "восьми", "девяти",  # i18n: keep
            *(word[:-1] + "и" for word in _TEENS))  # i18n: keep  # fmt: skip
_TENS = ("двадцать", "тридцать", "сорок", "пятьдесят", "шестьдесят", "семьдесят", "восемьдесят",  # i18n: keep
         "девяносто")  # i18n: keep  # fmt: skip
_TENS_OF = ("двадцати", "тридцати", "сорока", "пятидесяти", "шестидесяти", "семидесяти", "восьмидесяти",  # i18n: keep
            "девяноста")  # i18n: keep  # fmt: skip
_HUNDREDS = ("сто", "двести", "триста", "четыреста", "пятьсот", "шестьсот", "семьсот", "восемьсот",  # i18n: keep
             "девятьсот")  # i18n: keep  # fmt: skip
_HUNDREDS_OF = ("ста", "двухсот", "трёхсот", "четырёхсот", "пятисот", "шестисот", "семисот", "восьмисот",  # i18n: keep
                "девятисот")  # i18n: keep  # fmt: skip
_DAYS = ("первого", "второго", "третьего", "четвёртого", "пятого", "шестого", "седьмого", "восьмого",  # i18n: keep
         "девятого", "десятого", *(word[:-1] + "ого" for word in _TEENS[1:]), "двадцатого")  # i18n: keep  # fmt: skip
_OF = {"с", "со", "до", "от", "около", "после", "более", "менее", "свыше", "больше", "меньше", "из", "к"}  # i18n: keep
_TO = {"одного": "одному", "двух": "двум", "трёх": "трём", "четырёх": "четырём"}  # «к трём»  # i18n: keep
_UNITS = {"%": ("процент", "процента", "процентов"), "₽": ("рубль", "рубля", "рублей")}  # i18n: keep
_MONTH = r"(?=\s+(?:январ|феврал|март|апрел|ма[йя]|июн|июл|август|сентябр|октябр|ноябр|декабр))"  # i18n: keep
_YEAR = r"\s*(?:год|г\.)"  # i18n: keep


def _named(number: int, of: bool, she: bool = False) -> str:
    """A number below a million in Russian words; `of` - as «до» asks for it; `she` - what is counted is a «she»."""
    ones, tens, hundreds = (_ONES_OF, _TENS_OF, _HUNDREDS_OF) if of else (_ONES, _TENS, _HUNDREDS)
    said: list[str] = []
    if number >= 1000:
        thousands = number // 1000
        if thousands > 1:
            said.append(_named(thousands, of, she=True))
        last = 0 if 10 < thousands % 100 < 20 else thousands % 10
        one, few = ("тысячи", "тысяч") if of else ("тысяча", "тысячи")  # i18n: keep
        said.append(one if last == 1 else few if 1 < last < 5 else "тысяч")  # i18n: keep
    rest = number % 1000
    if rest >= 100:
        said.append(hundreds[rest // 100 - 1])
    rest %= 100
    if rest >= 20:
        said.append(tens[rest // 10 - 2])
        rest %= 10
    if rest or not said:
        hers = {1: "одной" if of else "одна", 2: "двух" if of else "две"} if she else {}  # i18n: keep
        said.append(hers.get(rest, ones[rest]))
    return " ".join(said)


def _phone(found: re.Match[str]) -> str:
    """A phone number, by the groups it is said in: «восемь, восемьсот, пятьсот пятьдесят пять, ...»."""
    figures = re.sub(r"\D", "", found.group())
    first = 1 if figures[0] in "78" else 0  # the country's
    groups = [figures[a:b] for a, b in ((0, first), (first, first + 3), (first + 3, first + 6), (first + 6, first + 8),
                                        (first + 8, None))]  # fmt: skip
    said = []
    for group in filter(None, groups):
        bare = group.lstrip("0")
        nothing = ["ноль"] * (len(group) - len(bare))  # i18n: keep
        said.append(" ".join([*nothing, *([_named(int(bare), False)] if bare else [])]))
    return ", ".join(said)


_SPAN = r"(\bс\s+)?(?<![\w:.,-])(\d{1,2}:\d\d)\s?[-–—]\s?(\d{1,2}:\d\d)(?![\w:])"  # «8:00-21:30»  # i18n: keep


def said(text: str) -> str:
    """A Russian line with its figures written out as they are said: hours, prices, shares, phone numbers, dates. What
    is not one of these - a year, a fraction, figures grown into a word (3D) - stays as it is written."""
    text = re.sub(_SPAN, r"с \2 до \3", text)  # (64.11)  # i18n: keep
    text = re.sub(r"(?<![\w.,])\+?\d(?:[\s()-]*\d){8,10}(?![\w-])", _phone, text)

    def asks(at: int, whole: str) -> str:
        before = re.search(r"([а-яё]+)\s+$", whole[:at].lower())  # i18n: keep
        return before.group(1) if before and before.group(1) in _OF else ""

    def to(word: str, words: str) -> str:
        head, _space, last = words.rpartition(" ")
        return f"{head} {_TO[last]}".strip() if word == "к" and last in _TO else words  # i18n: keep

    def hour(found: re.Match[str]) -> str:
        word, minutes = asks(found.start(), found.string), found.group(2)
        hours = to(word, _named(int(found.group(1)), bool(word)))
        if minutes == "00":
            return hours if word else f"{hours} ноль-ноль"  # i18n: keep
        if minutes[0] == "0":
            return f"{hours} ноль {_named(int(minutes), False)}"  # i18n: keep
        return f"{hours} {_named(int(minutes), bool(word))}"

    text = re.sub(r"(?<![\w:])([01]?\d|2[0-4]):([0-5]\d)(?![\w:])", hour, text)
    text = re.sub(r"(?<![\w.,])([12]?\d|3[01])" + _MONTH, lambda m: _day(int(m.group(1))), text)

    def number(found: re.Match[str]) -> str:
        figures, sign = re.sub(r"\s", "", found.group(1)), found.group(2) or ""
        if figures.endswith("000000") and len(figures) < 10 and not sign:
            millions = int(figures) // 1000000
            last = 0 if 10 < millions % 100 < 20 else millions % 10
            end = "" if last == 1 else "а" if 1 < last < 5 else "ов"  # i18n: keep
            return f"{_named(millions, False)} миллион{end}"  # i18n: keep
        if len(figures) > LONGEST or (figures[0] == "0" and figures != "0"):
            return " ".join(_ONES[int(figure)] for figure in figures)
        word, value = asks(found.start(), found.string), int(figures)
        counted = re.match(r"\s+([а-яё]+)", found.string[found.end() :].lower())  # i18n: keep
        last = 0 if 10 < value % 100 < 20 else value % 10
        hers = not sign and counted and counted.group(1)[-1:] in (
            ("а", "я") if last == 1 and not word else ("ы", "и")) and last in (1, 2)  # i18n: keep  # fmt: skip
        words = to(word, _named(value, bool(word), she=bool(hers)))
        if not sign:
            return words
        one, few, many = _UNITS[sign]
        return f"{words} {(few if word else one) if last == 1 else few if 1 < last < 5 and not word else many}"

    numbers = r"(?<![\w.,:])(\d{1,3}(?:[ \u00a0\u202f]\d{3})+|\d+)(?:\s*([%₽]))?(?![\w:]|[.,]\d|" + _YEAR + ")"
    return re.sub(numbers, number, text)


def _day(day: int) -> str:
    """«5 сентября» is «пятого»."""
    if day <= len(_DAYS):
        return _DAYS[day - 1]
    return "тридцатого" if day == 30 else f"{_TENS[(day // 10) - 2]} {_DAYS[day % 10 - 1]}"  # i18n: keep


# what a number's words are worth, each form of them
_WORTH = {word: n for names in (_ONES, _ONES_OF) for n, word in enumerate(names)} | {
    word: 10 * n for names in (_TENS, _TENS_OF) for n, word in enumerate(names, start=2)} | {
    word: 100 * n for names in (_HUNDREDS, _HUNDREDS_OF) for n, word in enumerate(names, start=1)} | {
    "одна": 1, "одной": 1, "одному": 1, "две": 2, "двум": 2, "трём": 3, "четырём": 4,  # i18n: keep
    "тысяча": 1000, "тысячи": 1000, "тысяч": 1000}  # i18n: keep  # fmt: skip
WRONG_FIGURE = 0.5  # the most a reading is like its line when a number in it was heard as another
# (64.11) what a recogniser writes otherwise than it is said here: the numbers of Portugal for Brazil's; a Korean hour
# by the numbers of minutes - «팔 시» for «여덟 시», read right by every voice
OTHERWISE: dict[str, tuple[tuple[str, Any], ...]] = {
    "pt": ((r"\bdezanove\b", "dezenove"), (r"\bdezasseis\b", "dezesseis"), (r"\bdezassete\b", "dezessete")),
    "ko": ((r"(?<![가-힣])(십[일이]?|[일이삼사오육칠팔구])(?= ?시)",
            lambda m: figures.HOURS_KO[figures.KO.index(m[1])]),),
}  # fmt: skip


# ...and what is said in a number or not, as one likes: «one hundred (and) ninety», «(ein)hundertneunzig»
UNSAID = {"en": (r"\band\b",), "de": (r"ein(?=hundert|tausend)",)}
ENDS = {"zh": 1, "ja": 1, "ko": 2}  # letters of a line's end that are a word or a syllable: the others' - 3


def in_words(text: str, language: str) -> str:
    """(64.11) A line with its figures written out as they are said in its language; as it is, of another's."""
    return said(text) if language == "ru" else figures.said(text, language)


def _bare(words: str) -> str:
    """The letters of words alone, as any recogniser writes them: no marks over them, no case, no stops, no spaces."""
    return "".join(ch for ch in unicodedata.normalize("NFKD", words.casefold()) if ch.isalpha())


def _alike(text: str, heard: str, language: str) -> float:
    """`alike`, of a language other than Russian. One whose figures are not written out here: where either the line or
    what was heard has a number in figures, they are compared by the rest of the words."""
    numbers: list[str] = []
    want, got = figures.said(text, language, numbers), figures.said(heard, language)
    for theirs, ours in OTHERWISE.get(language, ()):
        got = re.sub(theirs, ours, got, flags=re.I)
    for said_or_not in UNSAID.get(language, ()):
        want, got, *numbers = (re.sub(said_or_not, "", words) for words in (want, got, *numbers))
    one, other = _bare(want), _bare(got)
    if not one:
        return 1.0
    near = difflib.SequenceMatcher(None, one, other, autojunk=False)
    if (here := bool(re.search(r"\d", want))) or re.search(r"\d", got):  # its number in words is more than was heard
        return sum(block.size for block in near.get_matching_blocks()) / max(len(one if here else other), len(one) / 2)
    # the reading broke off: a line of ten signs lost its last and was still nine tenths of it
    alike = [block for block in near.get_matching_blocks() if block.size]
    if alike and alike[-1].b + alike[-1].size == len(other) and (
            len(one) - alike[-1].a - alike[-1].size >= ENDS.get(language, 3)):  # fmt: skip
        return min(near.ratio(), WRONG_FIGURE)
    # the last letter goes by what is counted in some of them: «veintiuno», «veintiuna», «veintiún»
    ends = {"es": "oa", "pt": "oa", "fr": "e"}.get(language, "")
    at = 0
    for number in (_bare(number).rstrip(ends) for number in numbers):  # each in its turn: «9月5日» has no 5 of «15 %»
        if (at := other.find(number, at)) < 0:
            return min(near.ratio(), WRONG_FIGURE)
        at += len(number)
    return near.ratio()


def alike(text: str, heard: str, language: str = "ru") -> float:
    """(64.10) How like a line is what a recogniser heard of its reading: 1 - letter for letter, 0 - nothing of it. The
    figures of both are put into words first: one writes «190 ₽» for what was said. A number heard as another one, or
    not heard, is a wrong reading however long the rest is. (64.11) `language` - the line's, '' - not known."""
    if language != "ru":
        return _alike(text, heard, language)
    heard = re.sub(r"(?<![\d:])(\d{1,2}):0(?![\d:])", r"\1:00", heard)  # «восемь ноль» written as 8:0  # i18n: keep
    want, got = (re.findall("[a-zа-яё]+", said(t).lower()) for t in (text, heard))  # i18n: keep
    worth = [{_WORTH[w] for w in words if _WORTH.get(w)} for words in (want, got)]
    one, other = ("".join(words).replace("ё", "е") for words in (want, got))  # i18n: keep
    near = difflib.SequenceMatcher(None, one, other, autojunk=False).ratio() if one else 1.0
    return min(near, WRONG_FIGURE) if worth[0] != worth[1] else near

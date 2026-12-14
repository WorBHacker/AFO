"""(64.11; DirectorIssues, problem 283) Figures written out as they are said, in nine languages; Russian has its own,
with its cases (common/spoken.py), twenty more are in common/counting.py. The narrator's voices misread them in every
language - «15 % Rabatt» came as «Fifteen Prozent», «Ouvert de 8h00» as «ouvert de haut», «9月5日» as another day (the
stand, 2026-12-13: three models of voice, two voices each).

What is known here: whole numbers under a million, hours, shares, prices by their sign, fractions, days of a month,
phone numbers, «8:00-21:30» and «8-10 people». What is not - figures grown into a word (3D, A4), a number whose word
changes with what it counts - stays in figures: the voice guesses, as it did."""

from __future__ import annotations

import re
from collections.abc import Callable

from . import counting

_row = str.split  # words of numbers in their order, written in a row
_EN = _row(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
    "seventeen eighteen nineteen"
)
_EN_TENS = _row("twenty thirty forty fifty sixty seventy eighty ninety")
_DE = _row(
    "null eins zwei drei vier fünf sechs sieben acht neun zehn elf zwölf dreizehn vierzehn fünfzehn sechzehn "
    "siebzehn achtzehn neunzehn"
)
_DE_TENS = _row("zwanzig dreißig vierzig fünfzig sechzig siebzig achtzig neunzig")
_FR = _row(
    "zéro un deux trois quatre cinq six sept huit neuf dix onze douze treize quatorze quinze seize dix-sept "
    "dix-huit dix-neuf"
)
_FR_TENS = _row("vingt trente quarante cinquante soixante")
_ES = _row(
    "cero uno dos tres cuatro cinco seis siete ocho nueve diez once doce trece catorce quince dieciséis diecisiete "
    "dieciocho diecinueve veinte veintiuno veintidós veintitrés veinticuatro veinticinco veintiséis veintisiete "
    "veintiocho veintinueve"
)
_ES_TENS = _row("treinta cuarenta cincuenta sesenta setenta ochenta noventa")
_ES_HUNDREDS = _row(
    "ciento doscientos trescientos cuatrocientos quinientos seiscientos setecientos ochocientos novecientos"
)
_PT = _row(
    "zero um dois três quatro cinco seis sete oito nove dez onze doze treze quatorze quinze dezesseis dezessete "
    "dezoito dezenove"
)
_PT_TENS = _row("vinte trinta quarenta cinquenta sessenta setenta oitenta noventa")
_PT_HUNDREDS = _row("cento duzentos trezentos quatrocentos quinhentos seiscentos setecentos oitocentos novecentos")
_IT = _row(
    "zero uno due tre quattro cinque sei sette otto nove dieci undici dodici tredici quattordici quindici sedici "
    "diciassette diciotto diciannove"
)
_IT_TENS = _row("venti trenta quaranta cinquanta sessanta settanta ottanta novanta")
_HAN = "零一二三四五六七八九"
_HANGUL = "영일이삼사오육칠팔구"
HOURS_KO = _row("열두 한 두 세 네 다섯 여섯 일곱 여덟 아홉 열 열한 열두")  # an hour has numbers of its own
KO = _row("영 일 이 삼 사 오 육 칠 팔 구 십 십일 십이")  # ...and these are the others of the same


def _en(n: int) -> str:
    if n >= 1000:
        return f"{_en(n // 1000)} thousand" + (f" {_en(n % 1000)}" if n % 1000 else "")
    if n >= 100:
        return f"{_EN[n // 100]} hundred" + (f" {_en(n % 100)}" if n % 100 else "")
    return _EN[n] if n < 20 else _EN_TENS[n // 10 - 2] + (f"-{_EN[n % 10]}" if n % 10 else "")


def _de(n: int, end: bool = True) -> str:
    if n >= 1000:
        return f"{_de(n // 1000, False)}tausend" + (_de(n % 1000) if n % 1000 else "")
    if n >= 100:
        return f"{_de(n // 100, False)}hundert" + (_de(n % 100) if n % 100 else "")
    if n < 20:
        return "ein" if n == 1 and not end else _DE[n]
    return (f"{_de(n % 10, False)}und" if n % 10 else "") + _DE_TENS[n // 10 - 2]


def _fr(n: int) -> str:
    if n >= 1000:
        return ("" if n < 2000 else f"{_fr(n // 1000)} ") + "mille" + (f" {_fr(n % 1000)}" if n % 1000 else "")
    if n >= 100:
        many = n >= 200
        return (f"{_FR[n // 100]} " if many else "") + ("cents" if many and not n % 100 else "cent") + (
            f" {_fr(n % 100)}" if n % 100 else "")  # fmt: skip
    if n < 20:
        return _FR[n]
    if n >= 80:
        return "quatre-vingts" if n == 80 else f"quatre-vingt-{_FR[n - 80]}"
    tens, rest = (_FR_TENS[4], n - 60) if n >= 60 else (_FR_TENS[n // 10 - 2], n % 10)
    return tens if not rest else f"{tens} et {_FR[rest]}" if rest in (1, 11) else f"{tens}-{_FR[rest]}"


def _es(n: int) -> str:
    if n >= 1000:
        head = "" if n < 2000 else re.sub(r"uno$", "ún" if n // 1000 == 21 else "un", _es(n // 1000)) + " "
        return f"{head}mil" + (f" {_es(n % 1000)}" if n % 1000 else "")
    if n >= 100:
        return "cien" if n == 100 else _ES_HUNDREDS[n // 100 - 1] + (f" {_es(n % 100)}" if n % 100 else "")
    return _ES[n] if n < 30 else _ES_TENS[n // 10 - 3] + (f" y {_ES[n % 10]}" if n % 10 else "")


def _pt(n: int) -> str:
    if n >= 1000:
        rest = n % 1000
        glue = " e " if rest and (rest < 100 or not rest % 100) else " "
        return ("" if n < 2000 else f"{_pt(n // 1000)} ") + "mil" + (f"{glue}{_pt(rest)}" if rest else "")
    if n >= 100:
        return "cem" if n == 100 else _PT_HUNDREDS[n // 100 - 1] + (f" e {_pt(n % 100)}" if n % 100 else "")
    return _PT[n] if n < 20 else _PT_TENS[n // 10 - 2] + (f" e {_PT[n % 10]}" if n % 10 else "")


def _it(n: int) -> str:
    if n >= 1000:
        return ("mille" if n < 2000 else f"{_it(n // 1000)}mila") + (_it(n % 1000) if n % 1000 else "")
    if n >= 100:
        return ("" if n < 200 else _IT[n // 100]) + "cento" + (_it(n % 100) if n % 100 else "")
    if n < 20:
        return _IT[n]
    tens, one = _IT_TENS[n // 10 - 2], n % 10
    return tens if not one else (tens[:-1] if one in (1, 8) else tens) + ("tré" if one == 3 else _IT[one])


def _signs(n: int, ones: str, units: tuple[str, str, str, str], *, one: bool, gaps: bool) -> str:
    """A number by the signs of Chinese, Japanese, Korean: `units` - ten, a hundred, a thousand, ten thousand; `one` -
    whether one hundred is said with its one, `gaps` - whether a gap in the figures is said («一百零五»)."""
    if n >= 10000:
        head, rest = divmod(n, 10000)
        begins = "" if head == 1 and not one else _signs(head, ones, units, one=one, gaps=gaps)
        gap = ones[0] if gaps and 0 < rest < 1000 else ""
        return begins + units[3] + gap + (_signs(rest, ones, units, one=one, gaps=gaps) if rest else "")
    said, skipped, top = "", False, True
    for power, unit in ((1000, units[2]), (100, units[1]), (10, units[0]), (1, "")):
        digit = n // power % 10
        if not digit:
            skipped = bool(said)
            continue
        bare = digit == 1 and unit and (not one or (power == 10 and top))
        said += (ones[0] if gaps and skipped else "") + ("" if bare else ones[digit]) + unit
        skipped = top = False
    return said or ones[0]


def _zh(n: int) -> str:
    return _signs(n, _HAN, ("十", "百", "千", "万"), one=True, gaps=True)


def _ja(n: int) -> str:
    said = _signs(n, _HAN, ("十", "百", "千", "万"), one=False, gaps=False)
    return f"一{said}" if 10000 <= n < 20000 else said


def _ko(n: int) -> str:
    return _signs(n, _HANGUL, ("십", "백", "천", "만"), one=False, gaps=False)


NUMBER: dict[str, Callable[[int], str]] = {"en": _en, "de": _de, "fr": _fr, "es": _es, "pt": _pt, "it": _it, "zh": _zh,
                                           "ja": _ja, "ko": _ko}  # fmt: skip
KNOWN = frozenset({"ru", *NUMBER, *counting.NUMBER})  # the languages whose figures are written out for the voice
POINT = {"en": ".", "zh": ".", "ja": ".", "ko": "."}  # what begins a fraction, a comma elsewhere; the other - thousands
FRACTION = {"en": " point ", "de": " Komma ", "fr": " virgule ", "es": " coma ", "pt": " vírgula ", "it": " virgola ",
            "zh": "点", "ja": "点", "ko": " 점 "}  # fmt: skip
SHARE = {"en": "{} percent", "de": "{} Prozent", "fr": "{} pour cent", "es": "{} por ciento", "pt": "{} por cento",
         "it": "{} per cento", "zh": "百分之{}", "ja": "{}パーセント", "ko": "{} 퍼센트"}  # fmt: skip
# a sign of money -> its words: of one and of many; what stands before the hundredths
MONEY: dict[str, dict[str, tuple[str, str]]] = {
    "en": {"$": ("dollar", "dollars"), "€": ("euro", "euros"), "£": ("pound", "pounds"), "₽": ("rouble", "roubles")},
    "de": {"$": ("Dollar", "Dollar"), "€": ("Euro", "Euro"), "£": ("Pfund", "Pfund"), "₽": ("Rubel", "Rubel")},
    "fr": {"$": ("dollar", "dollars"), "€": ("euro", "euros"), "£": ("livre", "livres"), "₽": ("rouble", "roubles")},
    "es": {"$": ("dólar", "dólares"), "€": ("euro", "euros"), "£": ("libra", "libras"), "₽": ("rublo", "rublos")},
    "pt": {"R$": ("real", "reais"), "$": ("dólar", "dólares"), "€": ("euro", "euros"), "₽": ("rublo", "rublos")},
    "it": {"$": ("dollaro", "dollari"), "€": ("euro", "euro"), "£": ("sterlina", "sterline"), "₽": ("rublo", "rubli")},
    "zh": {"¥": ("元", "元"), "$": ("美元", "美元"), "€": ("欧元", "欧元"), "₽": ("卢布", "卢布")},
    "ja": {"¥": ("円", "円"), "$": ("ドル", "ドル"), "€": ("ユーロ", "ユーロ"), "₽": ("ルーブル", "ルーブル")},
    "ko": {"₩": ("원", "원"), "$": ("달러", "달러"), "€": ("유로", "유로"), "₽": ("루블", "루블")},
}
HUNDREDTHS = {"en": " and {} cents", "de": " {}", "fr": " {}", "es": " con {}", "pt": " e {}", "it": " e {}"}
# the word of one changes with what is counted («una taza», «ein Tee»): such a number before a word stays in figures
BY_WHAT_IT_COUNTS = {"de": (1,), "fr": (1,), "es": (1,), "pt": (1, 2), "it": (1,)}
NEVER_CHANGE = (11, 12, 71, 91)  # ...but these: «soixante et onze»
_MONTHS = "January|February|March|April|May|June|July|August|September|October|November|December"
_MONATE = "Januar|Februar|März|April|Mai|Juni|Juli|August|September|Oktober|November|Dezember"
_MOIS = "janvier|février|mars|avril|mai|juin|juillet|août|septembre|octobre|novembre|décembre"
_ORDINAL = {1: "first", 2: "second", 3: "third", 5: "fifth", 8: "eighth", 9: "ninth", 12: "twelfth"}


# «8:00-21:30» and «8-10»: how a dash between two hours and between two numbers is said; and the word before them that
# says the beginning of it already
SPAN = {
    "en": ("{} to {}", "{} to {}", ""), "de": ("{} bis {}", "{} bis {}", ""), "fr": ("de {} à {}", "{} à {}", "de"),
    "es": ("de {} a {}", "{} a {}", "de"), "pt": ("das {} às {}", "{} a {}", "das"),
    "it": ("dalle {} alle {}", "da {} a {}", "dalle|da"), "zh": ("{}到{}", "{}到{}", ""),
    "ja": ("{}から{}", "{}から{}", ""), "ko": ("{}부터 {}", "{}에서 {}", ""),
}  # fmt: skip
_AT = r"(?:[01]?\d|2[0-4])(?::[0-5]\d(?:\s?[ap]\.?m\b)?|\s?h(?:\s?[0-5]\d)?(?![^\W\d_])|\s?[ap]\.?m\b)"


def _spans(text: str, language: str, edge: str) -> str:
    """The text with the dash of a span of hours or of numbers in words."""
    hours, plain, begun = SPAN[language]

    def put(match: re.Match[str], how: str) -> str:
        if begun and re.search(rf"\b(?:{begun})\s*$", match.string[: match.start()], re.I):
            how = how[how.index("{") :]
        return how.format(match[1], match[2])

    def numbers(match: re.Match[str]) -> str:
        one, other = match[1], match[2]
        phone = len(one) > 2 and len(one) != len(other)
        return match.group() if phone or int(one) >= int(other) else put(match, plain)

    text = re.sub(rf"{edge}({_AT})\s?[-–—~〜]\s?({_AT})", lambda m: put(m, hours), text, flags=re.I)
    return re.sub(rf"{edge}(\d+)\s?[-–—~〜]\s?(\d+)(?![0-9A-Za-z]|[-–—.,:/]\d)", numbers, text)


def _ordinal(n: int) -> str:
    """The day of a month in English: «twenty-first»."""
    if n in _ORDINAL:
        return _ORDINAL[n]
    if n > 20 and n % 10:
        return f"{_EN_TENS[n // 10 - 2]}-{_ordinal(n % 10)}"
    return f"{_en(n)[:-1]}ieth" if n >= 20 else f"{_en(n)}th"


def _tag(n: int) -> str:
    """The day of a month in German, without its ending: «fünft», «einundzwanzigst»."""
    return {1: "erst", 3: "dritt", 7: "siebt", 8: "acht"}.get(n) or _de(n) + ("t" if n < 20 else "st")


def _hour(hours: int, minutes: int, language: str) -> str:
    """The time of a day as it is said."""
    number = NUMBER[language]
    if language == "en":
        rest = "o'clock" if not minutes else f"oh {_en(minutes)}" if minutes < 10 else _en(minutes)
        return f"{_en(hours)} {rest}"
    if language == "de":
        return f"{_de(hours, False)} Uhr" + (f" {_de(minutes)}" if minutes else "")
    if language == "fr":
        of = re.sub(r"un$", "une", _fr(hours))
        return f"{of} {'heure' if hours < 2 else 'heures'}" + (f" {_fr(minutes)}" if minutes else "")
    if language == "es":
        return re.sub(r"uno$", "una", _es(hours)) + (f" {_es(minutes)}" if minutes else "")
    if language == "pt":
        of = re.sub(r"dois$", "duas", re.sub(r"um$", "uma", _pt(hours)))
        return of + (f" e {_pt(minutes)}" if minutes else "")
    if language == "it":
        return ("una" if hours == 1 else _it(hours)) + (f" e {_it(minutes)}" if minutes else "")
    if language == "zh":
        return ("两" if hours == 2 else _zh(hours)) + "点" + (f"{_zh(minutes)}分" if minutes else "")
    if language == "ja":
        return f"{_ja(hours)}時" + (f"{_ja(minutes)}分" if minutes else "")
    of = HOURS_KO[hours] if 1 <= hours <= 12 else number(hours)
    return f"{of} 시" + (f" {_ko(minutes)} 분" if minutes else "")


_EDGE, _END = r"(?<![\w.,:/-])", r"(?![\w/]|[.,:-]\d)"  # a number stands alone: no part of a word, a code, a range
_SIGNS_EDGE = r"(?<![0-9A-Za-z.,:/-])"  # ...and among the Chinese, Japanese and Korean signs, written with no spaces
_SIGNS_END = r"(?![0-9A-Za-z/]|[.,:-]\d)"


def said(text: str, language: str, numbers: list[str] | None = None) -> str:
    """A line with its figures written out as they are said in this language - one of KNOWN but Russian; another's line
    stays as it is. `numbers` - where to put the numbers' own words, in their order: what a reading of the line must
    have."""
    if language in counting.NUMBER:
        return counting.said(text, language, numbers)
    if language not in NUMBER or not re.search(r"\d", text):
        return text
    number, signs = NUMBER[language], language in ("zh", "ja", "ko")
    edge, end = (_SIGNS_EDGE, _SIGNS_END) if signs else (_EDGE, _END)
    most = 10**8 if signs else 10**6  # «1,900,000원»
    found: dict[str, str] = {}  # a mark in the text -> the words that stand there, so that none is looked at twice
    order: dict[str, list[str]] = {}

    def keep(words: str, *own: str) -> str:
        mark = chr(0xE000 + len(found))
        found[mark] = words
        order[mark] = list(own)
        return mark

    def phone(match: re.Match[str]) -> str:
        groups = re.findall(r"\d+", match.group())
        said = [number(int(group)) if not signs and re.fullmatch(r"[1-9]00", group) else  # «eight hundred»
                ("" if signs else " ").join(number(int(figure)) for figure in group) for group in groups]  # fmt: skip
        return keep(("，" if language == "zh" else ", ").join(said), *said)

    def hour(match: re.Match[str]) -> str:
        hours, minutes = int(match[1]), int(match[2] or 0)
        words = _hour(hours, minutes, language)
        whole = _hour(hours, 0, language)
        first = re.split(r" e | (?:o'clock|Uhr|heures?|시)|[点時]", whole)[0]
        return keep(words, first, *([number(minutes)] if minutes else []))

    def half(match: re.Match[str]) -> str:
        hours, minutes = int(match[1]), int(match[2] or 0)  # «9 am», «9:05pm»
        rest = (f" oh {_en(minutes)}" if minutes < 10 else f" {_en(minutes)}") if minutes else ""
        return keep(f"{_en(hours)}{rest} {match[3].upper()}M", _en(hours), *([_en(minutes)] if minutes else []))

    def day(match: re.Match[str]) -> str:
        if language == "en":
            return match[1] + keep(_ordinal(int(match[2])), _ordinal(int(match[2])))
        if language == "fr":
            return keep("premier", "premier")
        asks = re.search(r"\b(zum|am|vom|beim|dem|den|ab|bis)\s*$", match.string[: match.start()], re.I)
        words = _tag(int(match[1])) + ("en" if asks else "er")
        return keep(words, _tag(int(match[1])))

    point = POINT.get(language, ",")
    thousands = "," if point == "." else r"[. \u00a0\u202f]"
    figures = rf"(\d{{1,3}}(?:{thousands}\d{{3}})+|\d+)(?:{re.escape(point)}(\d{{1,2}}))?"

    def parts(whole: str, rest: str | None) -> tuple[int, str]:
        return int(re.sub(r"\D", "", whole)), rest or ""

    def plain(whole: str, rest: str | None) -> tuple[str, list[str]]:
        value, after = parts(whole, rest)
        if value >= most or (whole[0] == "0" and len(whole) > 1):
            return "", []
        if not after:
            return number(value), [number(value)]
        tail = ("" if signs else " ").join(number(int(figure)) for figure in after)
        return number(value) + FRACTION[language] + tail, [number(value), tail]

    def price(match: re.Match[str]) -> str:
        sign, whole, rest = match["sign"] or match["after"], match["whole"], match["rest"]
        sign = {"￥": "¥"}.get(sign, sign)
        if sign not in MONEY[language] or (whole[0] == "0" and len(whole) > 1):
            return match.group()
        value, after = parts(whole, rest)
        if value >= most:
            return match.group()
        one, many = MONEY[language][sign]
        cents = int(after.ljust(2, "0")) if after else 0
        if signs:
            words, own = plain(whole, rest)
            return keep(words + (" " if language == "ko" else "") + one, *own)
        short = {"de": "ein", "fr": "un", "es": "un", "pt": "um", "it": "un"}.get(language, "one")
        head = short if value == 1 else number(value)
        tail = HUNDREDTHS[language].format(number(cents)) if cents else ""
        return keep(f"{head} {one if value == 1 else many}{tail}", head, *([number(cents)] if cents else []))

    def share(match: re.Match[str]) -> str:
        words, own = plain(match[1], match[2])
        return keep(SHARE[language].format(words), *own) if words else match.group()

    def alone(match: re.Match[str]) -> str:
        whole, rest = match[1], match[2]
        value, after = parts(whole, rest)
        tail = match.string[match.end() :]
        if not after and re.match(r"\s+[^\W\d_]", tail) and value % 100 not in NEVER_CHANGE and (
                value % 10 in BY_WHAT_IT_COUNTS.get(language, ())):  # fmt: skip
            return match.group()
        head, years = divmod(value, 100)  # four figures with no sign between them - a year: «twenty twenty-six»
        if language == "en" and not after and whole.isdigit() and 11 <= head < 21 and years >= 10:
            return keep(f"{_en(head)} {_en(years)}", f"{_en(head)} {_en(years)}")
        if language == "de" and not after and whole.isdigit() and 11 <= head < 20:
            words = f"{_de(head, False)}hundert{_de(years) if years else ''}"
            return keep(words, words)
        if language == "zh" and len(whole) == 4 and tail.startswith("年"):
            words = "".join(_HAN[int(figure)] for figure in whole)
            return keep(words, words)
        words, own = plain(whole, rest)
        if language in ("es", "pt") and not after and re.match(r"\s+[^\W\d_]+(as|iones|dades|ções|gens)\b", tail):
            words = re.sub(r"entos\b", "entas", words)  # «quinientas tazas»: the hundreds go by what they count
            own = [words]
        return keep(words, *own) if words else match.group()

    text = _spans(text, language, edge)
    text = re.sub(edge + r"\+?\d(?:[ ()\u00a0-]*\d){8,13}" + end, phone, text)
    if language == "en":
        text = re.sub(edge + r"(1[0-2]|[1-9])(?::([0-5]\d))?\s?([ap])(?:\.m\.|m\b)", half, text, flags=re.I)
    if language == "fr":
        text = re.sub(edge + r"([01]?\d|2[0-4])\s?[h:]\s?([0-5]\d)?(?![\w:])", hour, text)
    else:
        uhr = r"(?:\s*Uhr\b)?" if language == "de" else ""
        text = re.sub(edge + r"([01]?\d|2[0-4]):([0-5]\d)" + (r"(?![0-9A-Za-z:])" if signs else r"(?![\w:])") + uhr,
                      hour, text)  # fmt: skip
    if language == "en":
        text = re.sub(rf"\b((?:{_MONTHS}) )([12]?\d|3[01])(?:st|nd|rd|th)?(?![\w,.]*\d)", day, text)
    elif language == "de":
        text = re.sub(rf"{edge}([12]?\d|3[01])\.(?=\s+(?:{_MONATE})\b)", day, text)
    elif language == "fr":
        text = re.sub(rf"{edge}(1)(?:er)?(?=\s+(?:{_MOIS})\b)", day, text)
    elif language == "ko":  # the sixth month and the tenth have words of their own
        text = re.sub(edge + r"(6|10)(?=월)", lambda m: keep(*(("유",) * 2 if m[1] == "6" else ("시",) * 2)), text)
    money = r"R\$|[$€£¥￥₩₽]"
    named = figures.replace("(", "(?P<whole>", 1).replace(r"(\d{1,2})", r"(?P<rest>\d{1,2})")
    # a price has its sign before its figures or after them: one of the two, whichever is there
    before = rf"(?P<sign>{money})\s?{named}(?P<after>)(?![\w]|[.,]\d)"
    behind = rf"{edge}(?P<sign>){named}\s?(?P<after>{money})"
    text = re.sub(before, price, text)
    text = re.sub(behind, price, text)
    text = re.sub(edge + figures + r"[ \u00a0\u202f]?%", share, text)
    text = re.sub(edge + figures + end, alone, text)
    if numbers is not None:
        numbers += [word for ch in text for word in order.get(ch, ())]
    return re.sub("[\ue000-\uf8ff]", lambda m: found.get(m.group(), m.group()), text)

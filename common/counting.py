"""(64.11б; DirectorIssues, problem 285) Figures written out as they are said in the twenty languages that one voice
alone reads (VoxCPM2): hours, prices, shares, days of a month, phone numbers, spans. The nine first ones are in
common/figures.py, which calls this; Russian is in common/spoken.py. Until now the director wrote these numbers in words
itself, and its Polish said «20:30» for 21:30: nothing here could tell.

Every language has its own way to say the time, and a narrator says it that way: an ordinal in its case in Polish («od
ósmej»), twelve hours and a part of the day in Arabic and Filipino («alas nuwebe y medya ng gabi»), hours counted from
six in the morning in Swahili (21:30 - «saa tatu na nusu usiku»). The numbers themselves were held against Windows' own
speller (ICU), every one up to 2000 and a thousand greater ones."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass

_row = str.split  # words of numbers in their order, written in a row
JOIN = (
    "\u2060"  # between a number and what is written together with it: «21:30'a» is «yirmi bir otuza»; gone at the end
)
Parts = tuple[str, list[str]]  # the words, and the numbers' own among them: what a reading must have


def _whole(
    n: int,
    small: Callable[[int], str],
    hundred: Callable[[int], str],
    thousand: Callable[[int], str],
    million: Callable[[int], str],
    *,
    last: str = " ",
    glue: str = " ",
) -> str:
    """A number by its thousands: `small` says one under a hundred, the others say how many hundreds, thousands,
    millions there are. `last` - what stands before the last part when it is under a hundred («mia moja na tisini»)."""
    if not n:
        return small(0)
    said = [million(n // 10**6)] if n >= 10**6 else []
    said += [thousand(n // 1000 % 1000)] if n // 1000 % 1000 else []
    said += [hundred(n // 100 % 10)] if n // 100 % 10 else []
    rest = small(n % 100) if n % 100 else ""
    return glue.join(said) + (last if said and rest else "") + rest


# --- Danish, Norwegian, Swedish, Dutch, Finnish ---

_DA = _row("nul et to tre fire fem seks syv otte ni ti elleve tolv tretten fjorten femten seksten sytten atten nitten")
_DA_TENS = _row("tyve tredive fyrre halvtreds tres halvfjerds firs halvfems")
_NO = _row(
    "null ett to tre fire fem seks sju åtte ni ti elleve tolv tretten fjorten femten seksten sytten atten nitten"
)
_NO_TENS = _row("tjue tretti førti femti seksti sytti åtti nitti")
_SV = _row(
    "noll ett två tre fyra fem sex sju åtta nio tio elva tolv tretton fjorton femton sexton sjutton arton nitton"
)
_SV_TENS = _row("tjugo trettio fyrtio femtio sextio sjuttio åttio nittio")
_NL = _row(
    "nul één twee drie vier vijf zes zeven acht negen tien elf twaalf dertien veertien vijftien zestien zeventien "
    "achttien negentien"
)
_NL_TENS = _row("twintig dertig veertig vijftig zestig zeventig tachtig negentig")


def _da(n: int) -> str:
    def small(k: int) -> str:
        one = "en" if k % 10 == 1 else _DA[k % 10]
        return _DA[k] if k < 20 else (f"{one}og" if k % 10 else "") + _DA_TENS[k // 10 - 2]

    return _whole(
        n,
        small,
        lambda k: "hundrede" if k == 1 else f"{_DA[k]} hundrede",
        lambda k: "tusind" if k == 1 else f"{_da(k)} tusind",
        lambda k: "en million" if k == 1 else f"{_da(k)} millioner",
        last=" og ",
    )


def _no(n: int) -> str:
    def small(k: int) -> str:
        one = "en" if k % 10 == 1 else _NO[k % 10]
        return _NO[k] if k < 20 else _NO_TENS[k // 10 - 2] + (one if k % 10 else "")

    return _whole(
        n,
        small,
        lambda k: "hundre" if k == 1 else f"{_NO[k]} hundre",
        lambda k: "tusen" if k == 1 else f"{_no(k)} tusen",
        lambda k: "en million" if k == 1 else f"{_no(k)} millioner",
        last=" og ",
    )


def _sv(n: int) -> str:
    def small(k: int) -> str:
        return _SV[k] if k < 20 else _SV_TENS[k // 10 - 2] + (_SV[k % 10] if k % 10 else "")

    under = (f"{_SV[n // 100 % 10]}hundra" if n // 100 % 10 else "") + (small(n % 100) if n % 100 or not n else "")
    thousands = n // 1000 % 1000
    said = (
        [f"{'en' if n < 2 * 10**6 else _sv(n // 10**6)} miljon{'er' if n >= 2 * 10**6 else ''}"] if n >= 10**6 else []
    )
    said += ["ettusen" if thousands == 1 else f"{_sv(thousands)}tusen".replace("ttt", "tt")] if thousands else []
    return " ".join([*said, under] if under else said)


def _nl(n: int) -> str:
    def small(k: int) -> str:
        if k < 20:
            return _NL[k]
        one = "een" if k % 10 == 1 else _NL[k % 10]
        return (f"{one}{'ën' if one.endswith('e') else 'en'}" if k % 10 else "") + _NL_TENS[k // 10 - 2]

    hundreds = n // 100 % 10
    under = ("" if not hundreds else "honderd" if hundreds == 1 else f"{_NL[hundreds]}honderd") + (
        small(n % 100).replace("één", "een" if hundreds else "één") if n % 100 or not n else "")  # fmt: skip
    thousands = n // 1000 % 1000
    said = [f"{_nl(n // 10**6)} miljoen"] if n >= 10**6 else []
    said += ["duizend" if thousands == 1 else f"{_nl(thousands)}duizend"] if thousands else []
    return " ".join([*said, under] if under else said)


# Finnish: the nominative, the genitive («15 %:n»), and from what hour till what: «kahdeksasta kahteenkymmeneenyhteen»
_FI = {
    "": _row("nolla yksi kaksi kolme neljä viisi kuusi seitsemän kahdeksan yhdeksän kymmenen kymmentä sata sataa "
             "tuhat tuhatta"),
    "n": _row("nollan yhden kahden kolmen neljän viiden kuuden seitsemän kahdeksan yhdeksän kymmenen kymmenen sadan "
              "sadan tuhannen tuhannen"),
    "sta": _row("nollasta yhdestä kahdesta kolmesta neljästä viidestä kuudesta seitsemästä kahdeksasta yhdeksästä "
                "kymmenestä kymmenestä sadasta sadasta tuhannesta tuhannesta"),
    "een": _row("nollaan yhteen kahteen kolmeen neljään viiteen kuuteen seitsemään kahdeksaan yhdeksään kymmeneen "
                "kymmeneen sataan sataan tuhanteen tuhanteen"),
}  # fmt: skip
_FI_MILLION = {"": "miljoonaa", "n": "miljoonan", "sta": "miljoonasta", "een": "miljoonaan"}


def _fi(n: int, case: str = "") -> str:
    words = _FI[case]
    if n >= 10**6:
        head = ("miljoona" if not case else _FI_MILLION[case]) if n < 2 * 10**6 else (
            f"{_fi(n // 10**6, case)} {_FI_MILLION[case]}")  # fmt: skip
        return head + (f" {_fi(n % 10**6, case)}" if n % 10**6 else "")
    said = ""
    if n >= 1000:
        said += words[14] if n < 2000 else _fi(n // 1000, case) + words[15]
    if hundreds := n // 100 % 10:
        said += words[12] if hundreds == 1 else words[hundreds] + words[13]
    rest = n % 100
    if 10 < rest < 20:
        said += f"{words[rest - 10]}toista"
    elif rest == 10:
        said += words[10]
    else:
        said += (words[rest // 10] + words[11] if rest > 10 else "") + (words[rest % 10] if rest % 10 else "")
    return said or words[0]


# --- Polish: a number and a noun change with each other, an hour is an ordinal ---

_PL = _row(
    "zero jeden dwa trzy cztery pięć sześć siedem osiem dziewięć dziesięć jedenaście dwanaście trzynaście czternaście "
    "piętnaście szesnaście siedemnaście osiemnaście dziewiętnaście"
)
_PL_TENS = _row("dwadzieścia trzydzieści czterdzieści pięćdziesiąt sześćdziesiąt siedemdziesiąt osiemdziesiąt "
                "dziewięćdziesiąt")  # fmt: skip
_PL_HUNDREDS = _row("sto dwieście trzysta czterysta pięćset sześćset siedemset osiemset dziewięćset")
_PL_OF = _row(  # ...and the same after «od», «do»: the genitive
    "zera jednego dwóch trzech czterech pięciu sześciu siedmiu ośmiu dziewięciu dziesięciu jedenastu dwunastu "
    "trzynastu czternastu piętnastu szesnastu siedemnastu osiemnastu dziewiętnastu"
)
_PL_TENS_OF = _row("dwudziestu trzydziestu czterdziestu pięćdziesięciu sześćdziesięciu siedemdziesięciu "
                   "osiemdziesięciu dziewięćdziesięciu")  # fmt: skip
_PL_HUNDREDS_OF = _row("stu dwustu trzystu czterystu pięciuset sześciuset siedmiuset ośmiuset dziewięciuset")
_PL_ORDINAL = _row("zerow pierwsz drug trzeci czwart piąt szóst siódm ósm dziewiąt dziesiąt jedenast dwunast trzynast "
                   "czternast piętnast szesnast siedemnast osiemnast dziewiętnast dwudziest")  # fmt: skip
_PL_FROM = r"\b(?:od|do|około|ok\.|koło|powyżej|poniżej|z|ze|niż)\s*$"


def _of_many(n: int, one: str, few: str, many: str) -> str:
    """The form of a noun beside a Polish number."""
    if n == 1:
        return one
    return few if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14 else many


def _pl(n: int, of: bool = False) -> str:
    ones, tens, hundreds = (_PL_OF, _PL_TENS_OF, _PL_HUNDREDS_OF) if of else (_PL, _PL_TENS, _PL_HUNDREDS)

    def small(k: int) -> str:
        last = "jeden" if k % 10 == 1 else ones[k % 10]  # «dwudziestu jeden»
        return ones[k] if k < 20 else tens[k // 10 - 2] + (f" {last}" if k % 10 else "")

    def many(k: int, one: str, few: str, lot: str, of_one: str) -> str:
        noun = (of_one if k == 1 else lot) if of else _of_many(k, one, few, lot)
        return noun if k == 1 else f"{_pl(k, of)} {noun}"

    return _whole(
        n,
        lambda k: "jeden" if of and n > 100 and k == 1 else small(k),
        lambda k: hundreds[k - 1],
        lambda k: many(k, "tysiąc", "tysiące", "tysięcy", "tysiąca"),
        lambda k: many(k, "milion", "miliony", "milionów", "miliona"),
    )


def _pl_ordinal(n: int, end: str) -> str:
    """«ósma», «dwudziestej pierwszej», «piątego»: an hour (under 25) or a day of a month. `end` - a, ej, ą, ego."""
    stems = [_PL_ORDINAL[n]] if n <= 20 else [_PL_ORDINAL[20] if n < 30 else "trzydziest"]
    stems += [_PL_ORDINAL[n % 10]] if n > 20 and n % 10 else []
    return " ".join(stem + ("i" if stem == "drug" and end[0] == "e" else "") + end for stem in stems)


def _pl_hour(hours: int, minutes: int, before: str, after: str) -> Parts:
    end = "a"
    if re.search(r"\b(?:od|do|o|po|około|ok\.|koło|godziny|godzinie|godz\.)\s*$", before, re.I):
        end = "ej"
    elif re.search(r"\b(?:na|przed|między|a|godzinę|godziną)\s*$", before, re.I):
        end = "ą"
    said = [_pl_ordinal(hours, end)] + ([f"zero {_pl(minutes)}" if minutes < 10 else _pl(minutes)] if minutes else [])
    return " ".join(said), said


def _pl_count(n: int, before: str, after: str) -> str:
    if re.match(r"\s+[^\W\d_]", after) and (n == 1 or (n % 10 == 2 and n % 100 != 12)) and not re.match(
            r"\s+(?:złot|rubl|euro|dolar|funt|procent)", after):  # fmt: skip
        return ""  # «dwa soki», «dwie kawy»: by what is counted
    return _pl(n, bool(re.search(_PL_FROM, before, re.I)))


# --- Greek ---

_EL = _row(
    "μηδέν ένα δύο τρία τέσσερα πέντε έξι επτά οκτώ εννέα δέκα έντεκα δώδεκα δεκατρία δεκατέσσερα δεκαπέντε δεκαέξι "
    "δεκαεπτά δεκαοκτώ δεκαεννέα"
)
_EL_TENS = _row("είκοσι τριάντα σαράντα πενήντα εξήντα εβδομήντα ογδόντα ενενήντα")
_EL_HUNDREDS = _row("διακόσι τριακόσι τετρακόσι πεντακόσι εξακόσι επτακόσι οκτακόσι εννιακόσι")
_EL_SHE = {1: "μία", 3: "τρεις", 4: "τέσσερις", 13: "δεκατρείς", 14: "δεκατέσσερις"}


def _el(n: int, she: bool = False) -> str:
    """`she` - with what is of the feminine: hours, «τρεις κούπες», thousands."""

    def small(k: int) -> str:
        if k < 20:
            return _EL_SHE.get(k, _EL[k]) if she else _EL[k]
        return _EL_TENS[k // 10 - 2] + (f" {small(k % 10)}" if k % 10 else "")

    return _whole(
        n,
        small,
        lambda k: ("εκατόν" if n % 100 else "εκατό") if k == 1 else _EL_HUNDREDS[k - 2] + ("ες" if she else "α"),
        lambda k: ("χίλιες" if she else "χίλια") if k == 1 else f"{_el(k, True)} χιλιάδες",
        lambda k: "ένα εκατομμύριο" if k == 1 else f"{_el(k)} εκατομμύρια",
    )


def _el_count(n: int, before: str, after: str) -> str:
    noun = re.match(r"\s+([^\W\d_]+)", after)
    if not noun or not (n % 10 in (1, 3, 4) or n >= 200):
        return _el(n)
    word = noun[1].lower()
    if word.startswith("ευρώ") or (n % 10 != 1 and word[-1] in "αά"):
        return _el(n)
    return _el(n, True) if n % 10 != 1 and word.endswith(("ες", "ές")) else ""


# --- Turkish, Indonesian, Malay, Vietnamese ---

_TR = _row("sıfır bir iki üç dört beş altı yedi sekiz dokuz")
_TR_TENS = _row("on yirmi otuz kırk elli altmış yetmiş seksen doksan")
_ID = _row("nol satu dua tiga empat lima enam tujuh delapan sembilan")
_MS = _row("kosong satu dua tiga empat lima enam tujuh lapan sembilan")
_VI = _row("không một hai ba bốn năm sáu bảy tám chín")


def _tr(n: int) -> str:
    return _whole(
        n,
        lambda k: _TR[k] if k < 10 else _TR_TENS[k // 10 - 1] + (f" {_TR[k % 10]}" if k % 10 else ""),
        lambda k: "yüz" if k == 1 else f"{_TR[k]} yüz",
        lambda k: "bin" if k == 1 else f"{_tr(k)} bin",
        lambda k: f"{_tr(k)} milyon",
    )


def _malay(n: int, ones: list[str]) -> str:
    def small(k: int) -> str:
        if k < 10:
            return ones[k]
        if k < 20:
            return {10: "sepuluh", 11: "sebelas"}.get(k) or f"{ones[k - 10]} belas"
        return f"{ones[k // 10]} puluh" + (f" {ones[k % 10]}" if k % 10 else "")

    return _whole(
        n,
        small,
        lambda k: "seratus" if k == 1 else f"{ones[k]} ratus",
        lambda k: "seribu" if k == 1 else f"{_malay(k, ones)} ribu",
        lambda k: f"{_malay(k, ones)} juta",
    )


def _vi(n: int) -> str:
    def small(k: int) -> str:
        if k < 10:
            return _VI[k]
        one = "lăm" if k % 10 == 5 else {1: "mốt", 4: "tư"}.get(k % 10, _VI[k % 10]) if k > 20 else _VI[k % 10]
        return ("mười" if k < 20 else f"{_VI[k // 10]} mươi") + (f" {one}" if k % 10 else "")

    rest = n % 1000
    said = [f"{_vi(n // 10**6)} triệu"] if n >= 10**6 else []
    said += [f"{_vi(n // 1000 % 1000)} nghìn"] if n // 1000 % 1000 else []
    if said and 0 < rest < 100:
        said.append("không trăm")
    elif rest >= 100:
        said.append(f"{_VI[rest // 100]} trăm")
    last = rest % 100
    return " ".join([*said, *(["linh"] if said and 0 < last < 10 else []), *([small(last)] if last or not n else [])])


# --- Hindi: every number under a hundred has a word of its own ---

_HI = _row(
    "शून्य एक दो तीन चार पाँच छह सात आठ नौ दस ग्यारह "
    "बारह तेरह चौदह पंद्रह सोलह सत्रह अठारह उन्नीस बीस इक्कीस बाईस तेईस "
    "चौबीस पच्चीस छब्बीस सत्ताईस अट्ठाईस उनतीस तीस इकतीस बत्तीस तैंतीस चौंतीस पैंतीस "
    "छत्तीस सैंतीस अड़तीस उनतालीस चालीस इकतालीस बयालीस तैंतालीस चौवालीस पैंतालीस छियालीस सैंतालीस "
    "अड़तालीस उनचास पचास इक्यावन बावन तिरेपन चौवन पचपन छप्पन सत्तावन अट्ठावन उनसठ "
    "साठ इकसठ बासठ तिरेसठ चौंसठ पैंसठ छियासठ सड़सठ अड़सठ उनहत्तर सत्तर इकहत्तर "
    "बहत्तर तिहत्तर चौहत्तर पचहत्तर छिहत्तर सतहत्तर अठहत्तर उन्यासी अस्सी इक्यासी बयासी तिरासी "
    "चौरासी पचासी छियासी सत्तासी अट्ठासी नवासी नब्बे इक्यानवे बानवे तिरानवे चौरानवे पंचानवे "
    "छियानवे सत्तानवे अट्ठानवे निन्यानवे"
)


def _hi(n: int) -> str:
    said = []
    for unit, word in ((10**7, "करोड़"), (10**5, "लाख"), (1000, "हज़ार"), (100, "सौ")):
        if n >= unit:
            said.append(f"{_hi(n // unit)} {word}")
            n %= unit
    return " ".join([*said, *([_HI[n]] if n or not said else [])])


# --- Arabic and Hebrew: a number goes by the gender of what is counted ---

# with a noun of the masculine (the numbers themselves look feminine), and with one of the feminine
_AR = _row("صفر واحد اثنان ثلاثة أربعة خمسة ستة سبعة ثمانية تسعة عشرة")
_AR_SHE = _row("صفر واحدة اثنتان ثلاث أربع خمس ست سبع ثماني تسع عشر")
_AR_TENS = _row("عشر ثلاث أربع خمس ست سبع ثمان تسع")
_AR_HUNDREDS = _row("مئة مئتان ثلاثمئة أربعمئة خمسمئة ستمئة سبعمئة ثمانمئة تسعمئة")
_AR_HOURS = _row("_ الواحدة الثانية الثالثة الرابعة الخامسة السادسة السابعة الثامنة التاسعة العاشرة")
_AR_DAYS = _row("الأول الثاني الثالث الرابع الخامس السادس السابع الثامن التاسع العاشر")
# the words after which a number is in the oblique: «من», «إلى», «حتى», «بـ»…
_AR_AFTER = r"(?:(?<!\w)(?:من|إلى|الى|حتى|في|على|عن|بعد|قبل|منذ|بين|نحو|حوالي|بسعر|بخصم|لمدة)\s+|[بلك]\u2060)$"


def _ar(n: int, she: bool = False, oblique: bool = False) -> str:
    """`she` - with a noun of the feminine; `oblique` - after «من» and the like: «وعشرين», not «وعشرون»."""
    ones, ten, two = (_AR_SHE if she else _AR), ("ين" if oblique else "ون"), ("ين" if oblique else "ان")

    def small(k: int) -> str:
        if k == 2:
            return ones[2][:-2] + two
        if k <= 10:
            return ones[k]
        if k < 20:
            tail = "عشرة" if she else "عشر"
            head = {11: "إحدى" if she else "أحد", 12: ("اثنت" if she else "اثن") + ("ي" if oblique else "ا")}
            return f"{head.get(k) or ones[k - 10]} {tail}"
        tens = _AR_TENS[k // 10 - 2] + ten
        return f"{small(k % 10)} و{tens}" if k % 10 else tens

    def many(k: int, one: str, few: str, lot: str) -> str:
        if k <= 2:
            return one if k == 1 else one + two
        return f"{_ar(k, False, oblique)} {few if 3 <= k % 100 <= 10 else one if not k % 100 else lot}"

    return _whole(
        n,
        small,
        lambda k: _AR_HUNDREDS[0] if k == 1 else f"مئت{two}" if k == 2 else _AR_HUNDREDS[k - 1],
        lambda k: many(k, "ألف", "آلاف", "ألفًا"),
        lambda k: many(k, "مليون", "ملايين", "مليونًا"),
        last=" و",
        glue=" و",
    )


def _ar_hour(hours: int, minutes: int, before: str, after: str) -> Parts:
    """«الثامنة صباحًا», «التاسعة والنصف مساءً»: twelve hours, and the part of the day unless it is written."""
    hour = {0: "الثانية عشرة", 11: "الحادية عشرة"}.get(hours % 12) or _AR_HOURS[hours % 12]
    rest = {0: "", 15: "الربع", 20: "الثلث", 30: "النصف"}.get(minutes)
    if rest is None:
        rest = f"{_ar(minutes, True, True)} {'دقائق' if 3 <= minutes <= 10 else 'دقيقة'}"
    part = "صباحًا" if hours % 24 < 12 else "ظهرًا" if hours < 15 else "مساءً"
    said = hour + (f" و{rest}" if rest else "")
    if not re.match(r"\s*(?:صباح|مساء|ظهر|عصر|ليل|فجر|بعد|في الصباح|في المساء)", after):
        said += f" {part}"
    if not re.search(r"(?:الساعة|من|إلى|الى|حتى|عند|قبل|بعد|[بلك]\u2060)\s*$", before):
        said = f"الساعة {said}"
    return said, [hour.removeprefix("ال"), *([rest] if rest else [])]


_AR_HE = _row("دولار ريال درهم جنيه دينار روبل يورو إعلان مشروب كوب فنجان كيلو متر يوم شهر عام")


def _ar_count(n: int, before: str, after: str) -> str:
    noun = re.match(r"\s+([^\W\d_]+)", after)
    word = noun[1] if noun else ""
    she = word.endswith(("ة", "ات")) and not word.startswith(tuple(_AR_HE))
    if n in (1, 2) and word:
        return ""  # «كوبان»: two is the noun's own form
    return _ar(n, she, bool(re.search(_AR_AFTER, before)))


_HE_HE = _row("אפס אחד שניים שלושה ארבעה חמישה שישה שבעה שמונה תשעה עשרה")
_HE_SHE = _row("אפס אחת שתיים שלוש ארבע חמש שש שבע שמונה תשע עשר")
_HE_TENS = _row("עשרים שלושים ארבעים חמישים שישים שבעים שמונים תשעים")
_HE_THOUSANDS = _row("שלושת ארבעת חמשת ששת שבעת שמונת תשעת עשרת")


def _he(n: int, she: bool = True) -> str:
    """As one counts - in the feminine, an hour too; else with a noun of the masculine."""
    ones = _HE_SHE if she else _HE_HE

    def small(k: int) -> str:
        if k <= 10:
            return ones[k]
        if k < 20:
            head = {11: "אחת" if she else "אחד", 12: "שתים" if she else "שניים"}.get(k) or ones[k - 10]
            return f"{head} {'עשרה' if she else 'עשר'}"
        return _HE_TENS[k // 10 - 2] + (f" ו{ones[k % 10]}" if k % 10 else "")

    def thousand(k: int) -> str:
        if k <= 10:
            return {1: "אלף", 2: "אלפיים"}.get(k) or f"{_HE_THOUSANDS[k - 3]} אלפים"
        return f"{_he(k, False)} אלף"

    return _whole(
        n,
        small,
        lambda k: {1: "מאה", 2: "מאתיים"}.get(k) or f"{_HE_SHE[k]} מאות",
        thousand,
        lambda k: "מיליון" if k == 1 else f"{'שני' if k == 2 else _he(k, False)} מיליון",
        last=" ו" if n % 100 < 20 else " ",
    )


def _he_count(n: int, before: str, after: str) -> str:
    noun = re.match(r"\s+([א-ת]+)", after)
    if not noun:
        return _he(n)
    word = noun[1]
    if n == 1:
        return ""  # it stands after its noun
    she = word in ("שנים", "שנה", "דקות", "שעות") or (word.endswith(("ות", "ה", "ת")) and word != "בית")
    return ("שתי" if she else "שני") if n == 2 else _he(n, she)


# --- Thai, Lao, Khmer, Burmese: written with no spaces ---

_TH = _row("ศูนย์ หนึ่ง สอง สาม สี่ ห้า หก เจ็ด แปด เก้า")
_LO = _row("ສູນ ໜຶ່ງ ສອງ ສາມ ສີ່ ຫ້າ ຫົກ ເຈັດ ແປດ ເກົ້າ")
_KM = _row("សូន្យ មួយ ពីរ បី បួន ប្រាំ ប្រាំមួយ ប្រាំពីរ ប្រាំបី ប្រាំបួន")
_KM_TENS = _row("ដប់ ម្ភៃ សាមសិប សែសិប ហាសិប ហុកសិប ចិតសិប ប៉ែតសិប កៅសិប")
_MY = _row("သုည တစ် နှစ် သုံး လေး ငါး ခြောက် ခုနစ် ရှစ် ကိုး")


def _units(n: int, names: tuple[str, ...], small: Callable[[int], str], joint: str = "") -> str:
    """A number by units of ten each - a million, a hundred thousand, ... a hundred -, the rest by `small`. `joint` -
    what a unit takes when something follows it."""
    said, powers = "", (10**6, 10**5, 10**4, 1000, 100)
    for power, name in zip(powers, names, strict=True):
        if n >= power:
            head, n = divmod(n, power)
            said += (_units(head, names, small, joint) if head >= 10 else small(head)) + name + (joint if n else "")
    return said + (small(n) if n or not said else "")


def _th(n: int) -> str:
    def small(k: int) -> str:
        if k < 10:
            return _TH[k]
        tens = {1: "", 2: "ยี่"}.get(k // 10, _TH[k // 10])
        return f"{tens}สิบ" + ("เอ็ด" if k % 10 == 1 else _TH[k % 10] if k % 10 else "")

    return _units(n, ("ล้าน", "แสน", "หมื่น", "พัน", "ร้อย"), small)


def _lo(n: int) -> str:
    def small(k: int) -> str:
        if k < 10:
            return _LO[k]
        tens = {1: "ສິບ", 2: "ຊາວ"}.get(k // 10) or f"{_LO[k // 10]}ສິບ"
        return tens + ("ເອັດ" if k % 10 == 1 else _LO[k % 10] if k % 10 else "")

    return _units(n, ("ລ້ານ", "ແສນ", "ໝື່ນ", "ພັນ", "ຮ້ອຍ"), small)


def _km(n: int) -> str:
    def small(k: int) -> str:
        return _KM[k] if k < 10 else _KM_TENS[k // 10 - 1] + (_KM[k % 10] if k % 10 else "")

    return _units(n, ("លាន", "សែន", "ម៉ឺន", "ពាន់", "រយ"), small)


def _my(n: int) -> str:
    def small(k: int) -> str:
        if k < 10:
            return _MY[k]
        tens = "" if k < 20 else _MY[k // 10]
        return f"{tens}ဆယ်" if not k % 10 else f"{tens}ဆယ့်{_MY[k % 10]}"

    said = _units(n, ("သန်း", "သိန်း", "သောင်း", "ထောင်", "ရာ"), small, "\0")
    return said.replace("ထောင်\0", "ထောင့်").replace("ရာ\0", "ရာ့").replace("\0", "")


# --- Swahili and Filipino ---

_SW = _row("sifuri moja mbili tatu nne tano sita saba nane tisa kumi")
_SW_TENS = _row("ishirini thelathini arobaini hamsini sitini sabini themanini tisini")
_SW_PART = r"\s*(?:za |ya )?(?:asubuhi|mchana|alasiri|jioni|usiku|alfajiri)"


def _sw(n: int) -> str:
    def small(k: int) -> str:
        if k <= 10:
            return _SW[k]
        return f"kumi na {_SW[k - 10]}" if k < 20 else _SW_TENS[k // 10 - 2] + (f" na {_SW[k % 10]}" if k % 10 else "")

    def thousand(k: int) -> str:  # a hundred thousand is «laki»: «elfu mia moja na tisini» is 100,090 as well
        if k < 100:
            return f"elfu {small(k)}"
        return f"laki {_SW[k // 100]}" + (f" na elfu {small(k % 100)}" if k % 100 else "")

    return _whole(n, small, lambda k: f"mia {_SW[k]}", thousand, lambda k: f"milioni {_sw(k)}", last=" na ")


def _sw_hour(hours: int, minutes: int, before: str, after: str) -> Parts:
    """The day begins at six in the morning: 8:00 is «saa mbili asubuhi», the second hour. One that has its part of the
    day written is told so already."""
    told = bool(re.match(_SW_PART, after, re.I))
    hour = _SW[hours] if told and hours <= 10 else _sw(hours) if told else _sw((hours - 6) % 12 or 12)
    rest = {0: "", 15: "robo", 30: "nusu"}.get(minutes)
    rest = f"dakika {_sw(minutes)}" if rest is None else rest
    part = "asubuhi" if 4 <= hours < 12 else "mchana" if 12 <= hours < 16 else "jioni" if 16 <= hours < 19 else "usiku"
    said = ("" if re.search(r"\bsaa\s*$", before, re.I) else "saa ") + hour + (f" na {rest}" if rest else "")
    return said + ("" if told else f" {part}"), [hour, *([rest] if rest else [])]


_TL = _row(
    "sero isa dalawa tatlo apat lima anim pito walo siyam sampu labing-isa labindalawa labintatlo labing-apat "
    "labinlima labing-anim labimpito labingwalo labinsiyam"
)
_TL_TENS = _row("dalawampu tatlumpu apatnapu limampu animnapu pitumpu walumpu siyamnapu")
# hours are counted in the words that came from Spanish
_TL_HOURS = _row("dose una dos tres kuwatro singko sais siyete otso nuwebe diyes onse dose")
_TL_MINUTES = {**dict(enumerate(_TL_HOURS[1:], start=1)), 13: "trese", 14: "katorse", 15: "kinse", 16: "disisais",
               17: "disisiyete", 18: "disiotso", 19: "disinuwebe"}  # fmt: skip


def _tl_with(words: str) -> str:
    """The number as it stands before what is counted: «siyamnapung piso», «apat na piso»."""
    return words + ("ng" if words[-1] in "aeiou" else "g" if words[-1] == "n" else " na")


def _tl(n: int) -> str:
    def small(k: int) -> str:
        return _TL[k] if k < 20 else _TL_TENS[k // 10 - 2] + (f"'t {_TL[k % 10]}" if k % 10 else "")

    def hundred(k: int) -> str:
        return f"{_tl_with(_TL[k])} {'raan' if k in (4, 6, 9) else 'daan'}"

    said = _whole(
        n, small, hundred, lambda k: f"{_tl_with(_tl(k))} libo", lambda k: f"{_tl_with(_tl(k))} milyon", last=" at "
    )
    return re.sub(r"\blibo (?!at\b)", "libo't ", said)  # «isang libo't siyam na raan»


def _tl_hour(hours: int, minutes: int, before: str, after: str) -> Parts:
    hour = _TL_HOURS[hours % 12]
    tens = {2: "beynte", 3: "trenta", 4: "kuwarenta", 5: "singkwenta"}.get(minutes // 10, "")
    rest = _TL_MINUTES.get(minutes) or (tens + (f" y {_TL_MINUTES[minutes % 10]}" if minutes % 10 else ""))
    rest = "medya" if minutes == 30 else rest
    said = ("" if re.search(r"\balas?\s*$", before, re.I) else "ala " if hour == "una" else "alas ") + hour
    said += f" y {rest}" if rest else ""
    part = "umaga" if 0 < hours < 12 else "tanghali" if hours == 12 else "hapon" if 12 < hours < 18 else "gabi"
    if not re.match(r"\s*(?:ng|sa) (?:umaga|tanghali|hapon|gabi|hatinggabi|madaling)", after, re.I):
        said += f" ng {part}"
    return said, [hour, *([rest] if rest else [])]


# --- what each language says around its numbers ---


def _plain_hour(
    number: Callable[[int], str],
    end: str = "",
    tail: str = "",
    between: str = " ",
    nought: str = "",
    begin: str = "",
    of: str = "",
) -> Callable[[int, int, str, str], Parts]:
    """An hour said as two numbers. `end` stands after the first («uur»), `tail` after the minutes, `nought` before
    minutes under ten, `begin` - the word for «at … o'clock», unless one of `of` stands there already."""

    def say(hours: int, minutes: int, before: str, after: str) -> Parts:
        own = [number(hours)]
        if minutes:
            own.append((f"{nought} " if nought and minutes < 10 else "") + number(minutes))
        head = "" if not begin or re.search(rf"(?:{of})\s*$", before, re.I) else begin
        return head + own[0] + end + (between + own[1] + tail if minutes else ""), own

    return say


def _fi_case(before: str, after: str) -> str:
    if re.match(rf"{JOIN}(?:sta|stä)|\s+(?:alkaen|lähtien)\b", after):
        return "sta"
    if re.match(rf"{JOIN}(?:een|iin|aan|ään)|\s+(?:asti|saakka|mennessä)\b", after):
        return "een"
    return "n" if re.match(rf"{JOIN}n\b", after) else ""


def _fi_hour(hours: int, minutes: int, before: str, after: str) -> Parts:
    """«Puoli kymmeneen illalla»: 21:30 by its two numbers is forty letters - two seconds of a film of nine."""
    case = _fi_case(before, after)
    if minutes == 30 and 12 <= hours < 24:
        half = f"puoli {_fi(hours - 11, case)}"
        return f"{half} {'iltapäivällä' if hours < 17 else 'illalla'}", [half]
    if (
        not minutes and 4 <= hours < 10 and re.match(rf"{JOIN}sta (?:1[2-9]|2[0-3]):30", after)
    ):  # ...till half past nine
        return f"{_fi(hours, case)} aamulla", [_fi(hours, case)]
    own = [_fi(hours, case)] + ([("nolla " if minutes < 10 else "") + _fi(minutes, case)] if minutes else [])
    return " ".join(own), own


def _el_hour(hours: int, minutes: int, before: str, after: str) -> Parts:
    own = [_el(hours, True)] + ([_el(minutes)] if minutes else [])
    return " και ".join(own), own


def _nordic_hour(
    number: Callable[[int], str],
    one: str,
    past: tuple[str, str],
    minute: tuple[str, str],
    joins: str,
    at: str,
    parts: tuple[str, ...],
) -> Callable[[int, int, str, str], Parts]:
    """Danish, Norwegian and Swedish hours as they are said aloud: «halv tio på kvällen», «kvart i syv om aftenen». By
    their two numbers they came wrong from both voices - «tjugoett trettio» as 28 and as 20, «atten femogfyrre» as
    eight (the stand, 2026-12-13, -14). `one` - one o'clock, `past` - the words for so many minutes past an hour and to
    it, `minute` - one minute, minutes, `joins` - «klockan» and the words it is not said again after, `at` - the word
    before a part of the day, `parts` - night, morning, forenoon, afternoon, evening."""

    def say(hours: int, minutes: int, before: str, after: str) -> Parts:
        near = (hours + (minutes >= 30)) % 12 or 12
        own, way = one if near == 1 else number(near), past[minutes > 30]
        if minutes in (15, 45):
            own = f"kvart {way} {own}"
        elif minutes == 30:
            own = f"halv {own}"
        said, heard = own, [own]
        if minutes not in (0, 15, 30, 45):
            off = minutes if minutes < 30 else 60 - minutes
            many = [number(off), own] if off > 1 else [own]
            said, heard = f"{f'{many[0]} {minute[1]}' if off > 1 else minute[0]} {way} {own}", many
        night, morning, forenoon, afternoon, evening = parts
        part = night if hours < 5 or hours == 24 else morning if hours < 10 else forenoon if hours < 12 else (
            "" if hours == 12 else afternoon if hours < 18 else evening)  # fmt: skip
        if part and not re.match(r"\s*(?:på |om |i )", after):
            said += f" {at} {part}"
        return ("" if re.search(rf"\b(?:{joins})\s*$", before, re.I) else joins.split("|")[0] + " ") + said, heard

    return say


def _th_hour(hours: int, minutes: int, before: str, after: str) -> Parts:
    """The day's own hours, as they are said aloud: «สามทุ่มครึ่ง» - 21:30 by its numbers is three times as long."""
    night = hours % 24
    number = _th(night if night < 12 else night - 12 if night < 19 else night - 18)
    if night in (0, 12):
        said, own = ("เที่ยงคืน" if not night else "เที่ยง"), []
    elif night < 6:
        said, own = f"ตี{number}", [number]
    elif night == 13:
        said, own = "บ่ายโมง", []
    elif night < 19:
        said, own = f"{'บ่าย' if 12 < night < 16 else ''}{number}โมง", [number]
    else:
        said, own = f"{number}ทุ่ม", [number]
    if minutes:
        said += "ครึ่ง" if minutes == 30 else f"{_th(minutes)}นาที"
        own += [] if minutes == 30 else [_th(minutes)]
    if not re.match(r"\s*ตอน", after):
        if 6 <= night < 12 and (night == 6 or not minutes):
            said += "ตอนเช้า" if minutes else "เช้า"
        elif 16 <= night < 19 and (night == 18 or not minutes):
            said += "ตอนเย็น" if minutes else "เย็น"
    return said, own or [said]


def _hi_hour(hours: int, minutes: int, before: str, after: str) -> Parts:
    own = [_hi(hours)] + ([_hi(minutes)] if minutes else [])
    return f"{own[0]} बजकर {own[1]} मिनट" if minutes else f"{own[0]} बजे", own


def _by_years(number: Callable[[int], str], hundred: str) -> Callable[[int], str]:
    """A year from 1100 to 1999 by its hundreds: «neunzehnhundert…»."""

    def say(n: int) -> str:
        return number(n // 100) + hundred + (number(n % 100) if n % 100 else "")

    return say


def _but_one(number: Callable[[int], str]) -> Callable[[int, str, str], str]:
    """One goes by what is counted («en kop», «et glas»): left to the voice before a word."""
    return lambda n, before, after: "" if n == 1 and re.match(r"\s+[^\W\d_]", after) else number(n)


@dataclass(frozen=True)
class Tongue:
    """How a language says what is written in figures."""

    number: Callable[[int], str]
    hour: Callable[[int, int, str, str], Parts]
    share: str  # {} - the number
    point: str  # what a fraction begins with
    spans: tuple[str, str, str]  # two hours, two numbers; the word before them that says their beginning already
    money: dict[str, tuple[str, ...]]  # a sign -> its word: of one, of many (Polish, Arabic: more forms)
    cents: str = " {}"  # ...and how the hundredths go after it
    count: Callable[[int, str, str], str] | None = None  # the number by what stands around it; '' - not known which
    year: Callable[[int], str] | None = None
    eats: str = ""  # what may stand after an hour and is said with it
    ready: tuple[tuple[str, str], ...] = ()  # what is written otherwise than it is to be looked for
    days: tuple[str, Callable[[int, str], str]] | None = None  # the months, and a day of them by what follows it
    signs: bool = False  # written with no spaces
    dotted: bool = False  # 8.00 is an hour
    first: bool = False  # the money's word stands before the number


_HOUR_WORD = (
    r"(?:kl\.?|klo|kello|klokken|klockan|pukul|jam|saat|godz\.?|godzin[aey]|om|fra|van|tot|til|från|till|od|do)"
)
_ORDINAL_DA = _row("nulte første anden tredje fjerde femte sjette syvende ottende niende tiende ellevte tolvte "
                   "trettende fjortende femtende sekstende syttende attende nittende tyvende")  # fmt: skip
_ORDINAL_NO = _row("nulte første andre tredje fjerde femte sjette sjuende åttende niende tiende ellevte tolvte "
                   "trettende fjortende femtende sekstende syttende attende nittende tjuende")  # fmt: skip
_ORDINAL_SV = _row("nollte första andra tredje fjärde femte sjätte sjunde åttonde nionde tionde elfte tolfte trettonde "
                   "fjortonde femtonde sextonde sjuttonde artonde nittonde tjugonde")  # fmt: skip
_ORDINAL_FI = _row("nollas ensimmäinen toinen kolmas neljäs viides kuudes seitsemäs kahdeksas yhdeksäs kymmenes")
_ORDINAL_FI_TILL = _row("nollanteen ensimmäiseen toiseen kolmanteen neljänteen viidenteen kuudenteen seitsemänteen "
                        "kahdeksanteen yhdeksänteen kymmenenteen")  # fmt: skip


def _da_day(n: int, after: str) -> str:
    if n <= 20:
        return _ORDINAL_DA[n]
    return "tredivte" if n == 30 else f"{'en' if n % 10 == 1 else _DA[n % 10]}og{'tyvende' if n < 30 else 'tredivte'}"


def _no_day(n: int, after: str) -> str:
    return _ORDINAL_NO[n] if n <= 20 else "trettiende" if n == 30 else _NO_TENS[n // 10 - 2] + _ORDINAL_NO[n % 10]


def _sv_day(n: int, after: str) -> str:
    return _ORDINAL_SV[n] if n <= 20 else "trettionde" if n == 30 else _SV_TENS[n // 10 - 2] + _ORDINAL_SV[n % 10]


def _fi_day(n: int, after: str) -> str:
    till = bool(re.match(r"\s+\w+\s+(?:asti|saakka|mennessä)\b", after))
    row, odd = (_ORDINAL_FI_TILL, ("yhdenteen", "kahdenteen")) if till else (_ORDINAL_FI, ("yhdes", "kahdes"))
    if n <= 10:
        return row[n]
    if n < 20:
        return (odd[n - 11] if n <= 12 else row[n - 10]) + "toista"
    return (odd[1] if n < 30 else row[3]) + row[10] + (row[n % 10] if n % 10 else "")


def _ar_day(n: int, after: str) -> str:
    if n <= 10:
        return f"{_AR_DAYS[n - 1]} من"
    one = "الحادي" if n % 10 == 1 else _AR_DAYS[n % 10 - 1] if n % 10 else ""
    tail = " عشر" if n < 20 else ("العشرين" if n < 30 else "الثلاثين")
    return (one + tail if n < 20 else f"{one} و{tail}" if one else tail) + " من"


_MIESIACE = "stycznia|lutego|marca|kwietnia|maja|czerwca|lipca|sierpnia|września|października|listopada|grudnia"
_MANEDER = "januar|februar|marts?|april|mai|maj|juni|juli|august|september|oktober|november|december|desember"
_MANADER = "januari|februari|mars|april|maj|juni|juli|augusti|september|oktober|november|december"
_MINES = (
    "Ιανουαρίου|Φεβρουαρίου|Μαρτίου|Απριλίου|Μαΐου|Ιουνίου|Ιουλίου|Αυγούστου|Σεπτεμβρίου|Οκτωβρίου|Νοεμβρίου|Δεκεμβρίου"
)
_KUUTA = "tammi|helmi|maalis|huhti|touko|kesä|heinä|elo|syys|loka|marras|joulu"
_SHUHUR = "يناير|فبراير|مارس|أبريل|ابريل|إبريل|مايو|يونيو|يوليو|أغسطس|اغسطس|سبتمبر|أكتوبر|اكتوبر|نوفمبر|ديسمبر"
_SUM = {"da": _da, "no": _no, "sv": _sv}
_DA_PARTS = ("natten", "morgenen", "formiddagen", "eftermiddagen", "aftenen")
_NO_PARTS = ("natten", "morgenen", "formiddagen", "ettermiddagen", "kvelden")
_SV_PARTS = ("natten", "morgonen", "förmiddagen", "eftermiddagen", "kvällen")

TONGUES: dict[str, Tongue] = {
    "ar": Tongue(
        _ar, _ar_hour, "{} بالمئة", "فاصلة", ("من {} إلى {}", "من {} إلى {}", "من"),
        {"$": ("دولار", "دولارات", "دولارًا"), "€": ("يورو", "يورو", "يورو"), "£": ("جنيه", "جنيهات", "جنيهًا"),
         "₽": ("روبل", "روبلات", "روبلًا"), "ر.س": ("ريال", "ريالات", "ريالًا"), "د.إ": ("درهم", "دراهم", "درهمًا"),
         "ج.م": ("جنيه", "جنيهات", "جنيهًا"), "﷼": ("ريال", "ريالات", "ريالًا")},
        " و{}", _ar_count, ready=((r"(?<![^\W_])([وف]?[بلك]|و)ـ?\s?(?=\d)", rf"\1{JOIN}"),),
        days=(_SHUHUR, _ar_day)),
    "da": Tongue(
        _da, _nordic_hour(_da, "et", ("over", "i"), ("et minut", "minutter"), "klokken|til|og", "om", _DA_PARTS),
        "{} procent", "komma",
        ("fra {} til {}", "{} til {}", "fra|mellem|klokken"),
        {"$": ("dollar", "dollar"), "€": ("euro", "euro"), "£": ("pund", "pund"), "₽": ("rubel", "rubler"),
         "kr.": ("krone", "kroner"), "kr": ("krone", "kroner"), "DKK": ("krone", "kroner")},
        " og {}", _but_one(_da), _by_years(_da, " hundrede og "), ready=((r"\b([Kk])l\.?(?=\s*\d)", r"\1lokken"),),
        days=(_MANEDER, _da_day), dotted=True),
    "nl": Tongue(
        _nl, _plain_hour(_nl, end=" uur"), "{} procent", "komma", ("van {} tot {}", "{} tot {}", "van|tussen"),
        {"$": ("dollar", "dollar"), "€": ("euro", "euro"), "£": ("pond", "pond"), "₽": ("roebel", "roebel")},
        year=_by_years(_nl, "honderd"), eats=r"\s*(?:uur|u\.?)(?!\w)", dotted=True),
    "fi": Tongue(
        _fi, _fi_hour, "{} prosenttia", "pilkku", (f"{{}}{JOIN}sta {{}}{JOIN}een", f"{{}}{JOIN}sta {{}}{JOIN}een", ""),
        {"$": ("dollari", "dollaria"), "€": ("euro", "euroa"), "£": ("punta", "puntaa"), "₽": ("rupla", "ruplaa")},
        count=lambda n, before, after: _fi(n, _fi_case(before, after)),
        ready=((r"(?<=[\d%]):(?=(?:st[aä]|een|iin|aan|ään|n)(?!\w))", JOIN), (r"\b([Kk])lo\.?(?=\s*\d)", r"\1ello")),
        days=(rf"(?:{_KUUTA})kuu(?:ta|n|ssa)", _fi_day), dotted=True),
    "el": Tongue(
        _el, _el_hour, "{} τοις εκατό", "κόμμα", ("από τις {} έως τις {}", "{} έως {}", "από τις|από"),
        {"$": ("δολάριο", "δολάρια"), "€": ("ευρώ", "ευρώ"), "₽": ("ρούβλι", "ρούβλια")}, " και {} λεπτά", _el_count,
        days=(_MINES, lambda n, after: "πρώτη" if n == 1 else _el(n, True))),
    "he": Tongue(
        _he, _plain_hour(_he, nought="אפס"), "{} אחוז", "נקודה", (f"מ{JOIN}{{}} עד {{}}", "{} עד {}", "משעה|בין|שעות"),
        {"₪": ("שקל", "שקלים"), 'ש"ח': ("שקל", "שקלים"), "ש״ח": ("שקל", "שקלים"), "$": ("דולר", "דולר"),
         "€": ("אירו", "אירו"), "₽": ("רובל", "רובל")},
        " ו{}", _he_count, ready=((r"(?<![א-ת])([ושמבלהכ]{1,2})[-־–]?(?=\d)", rf"\1{JOIN}"),)),
    "hi": Tongue(
        _hi, _hi_hour, "{} प्रतिशत", "दशमलव", ("{} से {} तक", "{} से {}", ""),
        {"₹": ("रुपया", "रुपये"), "$": ("डॉलर", "डॉलर"), "€": ("यूरो", "यूरो"), "£": ("पाउंड", "पाउंड"),
         "₽": ("रूबल", "रूबल"), "रु.": ("रुपया", "रुपये")},
        " {}", year=_by_years(_hi, " सौ "), eats=r"\s*बजे"),
    "id": Tongue(
        lambda n: _malay(n, _ID), _plain_hour(lambda n: _malay(n, _ID), nought="nol", begin="pukul ",
                                               of="pukul|jam|sampai|hingga"),
        "{} persen", "koma", ("{} sampai {}", "{} sampai {}", ""),
        {"Rp.": ("rupiah", "rupiah"), "Rp": ("rupiah", "rupiah"), "IDR": ("rupiah", "rupiah"), "$": ("dolar", "dolar"),
         "€": ("euro", "euro"), "₽": ("rubel", "rubel")},
        " {} sen", ready=((r"\b([Kk])e-(?=\d)", rf"\1e{JOIN}"),), dotted=True),
    "km": Tongue(
        _km, _plain_hour(_km, begin="ម៉ោង", of="ម៉ោង", tail="នាទី"), "{}ភាគរយ", "ក្បៀស", ("{} ដល់ {}", "{} ដល់ {}", ""),
        {"៛": ("រៀល", "រៀល"), "$": ("ដុល្លារ", "ដុល្លារ"), "€": ("អឺរ៉ូ", "អឺរ៉ូ"), "₽": ("រូប្ល", "រូប្ល")},
        " {} សេន", signs=True),
    "lo": Tongue(
        _lo, _plain_hour(_lo, end="ໂມງ", tail="ນາທີ", between=""), "{}ເປີເຊັນ", "ຈຸດ", ("{} ຫາ {}", "{} ຫາ {}", ""),
        {"₭": ("ກີບ", "ກີບ"), "$": ("ໂດລາ", "ໂດລາ"), "€": ("ເອີໂຣ", "ເອີໂຣ"), "₽": ("ຣູເບີນ", "ຣູເບີນ")},
        eats=r"\s*ໂມງ", signs=True),
    "ms": Tongue(
        lambda n: _malay(n, _MS), _plain_hour(lambda n: _malay(n, _MS), nought="kosong", begin="pukul ",
                                               of="pukul|jam|hingga|sampai"),
        "{} peratus", "perpuluhan", ("{} hingga {}", "{} hingga {}", ""),
        {"RM": ("ringgit", "ringgit"), "MYR": ("ringgit", "ringgit"), "$": ("dolar", "dolar"), "€": ("euro", "euro"),
         "₽": ("rubel", "rubel")}, " {} sen", ready=((r"\b([Kk])e-(?=\d)", rf"\1e{JOIN}"),), dotted=True),
    "my": Tongue(
        _my, _plain_hour(_my, end="နာရီ", tail="မိနစ်", between=""), "{}ရာခိုင်နှုန်း", "ဒသမ", ("{} မှ {}", "{} မှ {}", ""),
        {"Ks": ("ကျပ်", "ကျပ်"), "MMK": ("ကျပ်", "ကျပ်"), "$": ("ဒေါ်လာ", "ဒေါ်လာ"), "€": ("ယူရို", "ယူရို"),
         "₽": ("ရူဘယ်", "ရူဘယ်")}, eats=r"\s*နာရီ", signs=True),
    "no": Tongue(
        _no, _nordic_hour(_no, "ett", ("over", "på"), ("ett minutt", "minutter"), "klokken|til|og", "om", _NO_PARTS),
        "{} prosent", "komma",
        ("fra {} til {}", "{} til {}", "fra|mellom|klokken"),
        {"$": ("dollar", "dollar"), "€": ("euro", "euro"), "£": ("pund", "pund"), "₽": ("rubel", "rubler"),
         "kr.": ("krone", "kroner"), "kr": ("krone", "kroner"), "NOK": ("krone", "kroner")},
        " og {}", _but_one(_no), _by_years(_no, " hundre og "), ready=((r"\b([Kk])l\.?(?=\s*\d)", r"\1lokken"),),
        days=(_MANEDER, _no_day), dotted=True),
    "pl": Tongue(
        _pl, _pl_hour, "{} procent", "przecinek", ("od {} do {}", "od {} do {}", "od|między"),
        {"zł": ("złoty", "złote", "złotych", "złotego"), "PLN": ("złoty", "złote", "złotych", "złotego"),
         "$": ("dolar", "dolary", "dolarów", "dolara"), "€": ("euro",) * 4, "£": ("funt", "funty", "funtów", "funta"),
         "₽": ("rubel", "ruble", "rubli", "rubla")},
        " {}", _pl_count,
        ready=((r"\b([Ww]) godz\.(?=\s*\d)", r"\1 godzinach"), (r"\b([Oo]) godz\.(?=\s*\d)", r"\1 godzinie"),
               (r"\bgodz\.(?=\s*\d)", "godziny")),
        days=(_MIESIACE, lambda n, after: _pl_ordinal(n, "ego")), dotted=True),
    "sw": Tongue(
        _sw, _sw_hour, "asilimia {}", "nukta", ("kuanzia {} hadi {}", "{} hadi {}", "kuanzia|kutoka|saa"),
        {"TSh": ("shilingi", "shilingi"), "TZS": ("shilingi", "shilingi"), "KSh": ("shilingi", "shilingi"),
         "KES": ("shilingi", "shilingi"), "Sh": ("shilingi", "shilingi"), "$": ("dola", "dola"), "€": ("yuro", "yuro"),
         "₽": ("rubo", "rubo")}, " na senti {}", first=True),
    "sv": Tongue(
        _sv, _nordic_hour(_sv, "ett", ("över", "i"), ("en minut", "minuter"), "klockan|till|och", "på", _SV_PARTS),
        "{} procent", "komma",
        ("från {} till {}", "{} till {}", "från|mellan|klockan"),
        {"$": ("dollar", "dollar"), "€": ("euro", "euro"), "£": ("pund", "pund"), "₽": ("rubel", "rubel"),
         "kr": ("krona", "kronor"), "kr.": ("krona", "kronor"), "SEK": ("krona", "kronor")},
        " och {}", _but_one(_sv), _by_years(_sv, "hundra"), ready=((r"\b([Kk])l\.?(?=\s*\d)", r"\1lockan"),),
        days=(_MANADER, _sv_day), dotted=True),
    "tl": Tongue(
        _tl, _tl_hour, "{} porsiyento", "punto", ("{} hanggang {}", "{} hanggang {}", ""),
        {"₱": ("piso", "piso"), "PHP": ("piso", "piso"), "$": ("dolyar", "dolyar"), "€": ("euro", "euro"),
         "₽": ("ruble", "ruble")}, " at {} sentimo",
        lambda n, before, after: _tl_with(_tl(n)) if re.match(r"\s+(?!ng\b|na\b|at\b|hanggang\b|sa\b|ang\b)[^\W\d_]",
                                                              after) else _tl(n),
        ready=((r"\b([Aa])las?[- ](1[0-2]|[1-9])(?![\d:])", r"\2:00"), (r"\b([Ii])ka-(?=\d)", rf"\1ka{JOIN}"))),
    "th": Tongue(
        _th, _th_hour, "{}เปอร์เซ็นต์", "จุด", ("{} ถึง {}", "{} ถึง {}", ""),
        {"฿": ("บาท", "บาท"), "THB": ("บาท", "บาท"), "$": ("ดอลลาร์", "ดอลลาร์"), "€": ("ยูโร", "ยูโร"),
         "₽": ("รูเบิล", "รูเบิล")}, eats=r"\s*(?:น\.|นาฬิกา)", signs=True),
    "tr": Tongue(
        _tr, _plain_hour(_tr, nought="sıfır"), "yüzde {}", "virgül", ("{} ile {} arası", "{} ila {}", ""),
        {"₺": ("lira", "lira"), "TL": ("lira", "lira"), "$": ("dolar", "dolar"), "€": ("euro", "euro"),
         "£": ("sterlin", "sterlin"), "₽": ("ruble", "ruble")},
        ready=((r"(?<=[\d%])['’](?=[a-zçğıöşü])", JOIN),), dotted=True),
    "vi": Tongue(
        _vi, _plain_hour(_vi, end=" giờ"), "{} phần trăm", "phẩy", ("{} đến {}", "{} đến {}", ""),
        {"₫": ("đồng", "đồng"), "VNĐ": ("đồng", "đồng"), "VND": ("đồng", "đồng"), "đ": ("đồng", "đồng"),
         "$": ("đô la", "đô la"), "€": ("euro", "euro"), "₽": ("rúp", "rúp")}, eats=r"\s*giờ\b",
        ready=((r"(?<![\w.,:/-])([01]?\d|2[0-4])\s?[hH]\s?([0-5]\d)(?!\w)", r"\1:\2"),
               (r"(?<![\w.,:/-])([01]?\d|2[0-4])\s?[hH](?!\w)", r"\1:00"))),
}  # fmt: skip
NUMBER: dict[str, Callable[[int], str]] = {code: tongue.number for code, tongue in TONGUES.items()}
MOST = 10**9  # a number from here on is no price and no count: it stays in figures
_SEPARATORS = str.maketrans({"٫": ".", "٬": ",", "٪": "%", "\u00a0": " ", "\u202f": " "})
_EDGE, _END = r"(?<![\w.,:/-])", r"(?![\w/]|[.,:-]\d)"  # a number stands alone: no part of a word, a code, a range
_SIGNS_EDGE, _SIGNS_END = r"(?<![0-9A-Za-z.,:/-])", r"(?![0-9A-Za-z/]|[.,:-]\d)"  # ...in what is written with no spaces
# the thousands of a number are three figures after a point, a comma or a space, whatever the country; in India - two
_FIGURES = (
    r"(?P<whole>\d{1,3}(?P<sep>[., ])\d{3}(?:(?P=sep)\d{3})*(?!\d)|\d{1,2}(?:,\d\d)+,\d{3}|\d+)"
    r"(?:[.,](?P<rest>\d{1,2}))?"
)


def _coin(language: str, forms: tuple[str, ...], n: int, of: bool) -> str:
    """The money's word beside its number."""
    if language == "pl":
        return (forms[3] if n == 1 else forms[2]) if of else _of_many(n, *forms[:3])
    if language == "ar":
        return forms[1] if 3 <= n % 100 <= 10 else forms[0] if n % 100 <= 2 else forms[2]
    if language == "he":
        return forms[1] if 2 <= n <= 10 else forms[0]
    return forms[0] if n == 1 else forms[1]


def said(text: str, language: str, numbers: list[str] | None = None) -> str:
    """A line with its figures written out as they are said in this language - one of TONGUES. `numbers` - where to put
    the numbers' own words, in their order: what a reading of the line must have. What is not known how to say - a
    figure grown into a word, a number whose word goes by a noun not known - stays in figures."""
    own = TONGUES[language]
    line = "".join(str(unicodedata.decimal(ch)) if ch.isdecimal() else ch for ch in text.translate(_SEPARATORS))
    if not re.search(r"\d", line):
        return text
    number = own.number
    edge, end = (_SIGNS_EDGE, _SIGNS_END) if own.signs else (_EDGE, _END)
    found: dict[str, Parts] = {}  # a mark in the line -> the words that stand there, so that none is looked at twice

    def keep(words: str, parts: list[str]) -> str:
        mark = chr(0xE000 + len(found))
        found[mark] = (words, parts)
        return mark

    def around(match: re.Match[str]) -> tuple[str, str]:
        return match.string[: match.start()], match.string[match.end() :]

    def half(match: re.Match[str]) -> str:  # «9:30 PM», «9:30 م» - 21:30
        late = match[3][0] in "pPم"
        return f"{int(match[1]) % 12 + 12 * late}:{match[2] or '00'}"

    def dotted(match: re.Match[str]) -> str:  # «8.00», where a fraction has a comma
        before = match.string[: match.start()]
        clock = match[2] in ("00", "15", "30", "45") or re.search(rf"{_HOUR_WORD}\s*$", before, re.I)
        return f"{match[1]}:{match[2]}" if clock else match.group()

    def span(how: str) -> Callable[[re.Match[str]], str]:
        def put(match: re.Match[str]) -> str:
            before, after = around(match)
            one, other = match[1], match[2]
            if ":" not in one and (int(one) >= int(other) or (len(one) > 2 and len(one) != len(other))):
                return match.group()  # a phone number, a score
            form = how
            if own.spans[2] and re.search(rf"(?<!\w)(?:{own.spans[2]})\s*$", before, re.I):
                form = how[how.index("{") :]
            for tail in ("तक", "arası"):
                if form.endswith(tail) and after.lstrip().startswith(tail):
                    form = form.removesuffix(f" {tail}")
            return form.format(one, other)

        return put

    def phone(match: re.Match[str]) -> str:
        groups = [[number(int(figure)) for figure in group] for group in re.findall(r"\d+", match.group())]
        said = [("" if own.signs else " ").join(group) for group in groups]
        return keep((" " if own.signs else ", ").join(said), said)

    def hour(match: re.Match[str]) -> str:
        before, after = around(match)
        return keep(*own.hour(int(match[1]), int(match[2]), before, after))

    def worth(match: re.Match[str]) -> tuple[int, str] | None:
        whole, rest = match["whole"], match["rest"] or ""
        value = int(re.sub(r"\D", "", whole))
        return None if value >= MOST or (whole[0] == "0" and len(whole) > 1) else (value, rest)

    def counted(value: int, rest: str, before: str, after: str) -> Parts | None:
        """The number by what stands around it, with its fraction, if it has one."""
        if rest:
            tail = ("" if own.signs else " ").join(number(int(figure)) for figure in rest)
            return f"{number(value)}{'' if own.signs else ' '}{own.point}{'' if own.signs else ' '}{tail}", [
                number(value), tail]  # fmt: skip
        words = own.count(value, before, after) if own.count else number(value)
        return (words, [words]) if words else None

    def price(match: re.Match[str]) -> str:
        forms, known = own.money[match["sign"] or match["after"]], worth(match)
        if known is None:
            return match.group()
        (value, rest), (before, after) = known, around(match)
        cents = int(rest.ljust(2, "0")) if rest else 0
        of = language == "pl" and bool(re.search(_PL_FROM, before, re.I))
        coin = _coin(language, forms, value, of)
        if language == "pl":
            head = _pl(value, of)
        elif language == "ar":
            head = _ar(value, False, bool(re.search(_AR_AFTER, before)))
        elif language == "he":
            head = "שני" if value == 2 else _he(value, False)
        elif language == "tl":
            head = _tl_with(_tl(value))
        else:
            head = "en" if value == 1 and language in _SUM else number(value)
        if (value == 1 and language in ("ar", "he")) or own.first:
            words = f"{coin} {head}"
        else:
            words = f"{head}{'' if own.signs else ' '}{coin}"
        tail = number(cents) if cents else ""
        stop = "." if match["after"].endswith(".") and re.match(r"$|\s+[^\W\d_a-zæøåäö]", after) else ""  # «19 kr.»
        return keep(words + (own.cents.format(tail) if cents else "") + stop, [head, *([tail] if tail else [])])

    def share(match: re.Match[str]) -> str:
        known, (before, after) = worth(match), around(match)
        parts = counted(*known, before, "") if known else None
        if known is None or parts is None:
            return match.group()
        words, own_words = parts
        if language == "he" and not known[1]:
            words = _he(known[0], False)
        elif language == "ar" and not known[1]:
            words = _ar(known[0], False, bool(re.search(_AR_AFTER, before)))
        elif language == "tl":
            words = _tl_with(words)
        elif language == "fi" and after.startswith(f"{JOIN}n"):  # «15 %:n alennus»
            return keep(f"{_fi(known[0], 'n')} prosenti", [_fi(known[0], "n")])
        return keep(own.share.format(words), own_words if known[1] else [words])

    def day(match: re.Match[str]) -> str:
        assert own.days is not None
        words = own.days[1](int(match[1]), around(match)[1])
        return keep(words, [words.removesuffix(" من")])

    def alone(match: re.Match[str]) -> str:
        known, (before, after) = worth(match), around(match)
        if known is None:
            return match.group()
        value, rest = known
        if own.year and not rest and match["whole"].isdigit() and 1100 <= value < 2000 and value % 100 and not re.match(
                r"\s*[^\W\d_]", after):  # fmt: skip
            return keep(own.year(value), [own.year(value)])
        parts = counted(value, rest, before, after)
        return keep(*parts) if parts else match.group()

    halves = r"([ap])\.?\s?m\b\.?" + ("|([صم])(?!\\w)" if language == "ar" else "")
    line = re.sub(rf"{edge}(1[0-2]|0?[1-9])(?::([0-5]\d))?\s?({halves})", half, line, flags=re.I)
    for written, meant in own.ready:
        line = re.sub(written, meant, line)
    if own.dotted:
        money = "|".join(map(re.escape, own.money))
        clock = r"([01]?\d|2[0-4])[.:]([0-5]\d)"
        line = re.sub(rf"{_EDGE}{clock}\s?[-–—]\s?{clock}(?![\w:]|[.,]\d|\s?(?:%|{money}))", r"\1:\2-\3:\4", line)
        line = re.sub(rf"{_EDGE}([01]?\d|2[0-4])\.([0-5]\d)(?![\w:]|[.,]\d|\s?(?:%|{money}))", dotted, line)
    clock = r"(?:[01]?\d|2[0-4]):[0-5]\d"
    line = re.sub(rf"{edge}({clock})\s?[-–—~〜]\s?({clock})", span(own.spans[0]), line)
    line = re.sub(rf"{edge}(\d+)\s?[-–—~〜]\s?(\d+)(?![0-9A-Za-z]|[-–—.,:/]\d)", span(own.spans[1]), line)
    least = 7 if language in ("da", "no") else 8
    line = re.sub(rf"{edge}\+?\d(?:[ ()-]*\d){{{least},13}}{end}", phone, line)
    eats = f"(?:{own.eats})?" if own.eats else ""
    ends = r"(?![0-9A-Za-z:])" if own.signs else r"(?![\w:])"
    line = re.sub(rf"{edge}([01]?\d|2[0-4]):([0-5]\d){ends}{eats}", hour, line)
    if own.days:
        line = re.sub(rf"{edge}([12]?\d|3[01])\.?(?=\s+(?:{own.days[0]})(?!\w))", day, line, flags=re.I)
    signs = "|".join(re.escape(sign) for sign in sorted(own.money, key=len, reverse=True))
    letter = r"(?![^\W\d_])"  # «kr», «đ» are no beginnings of words
    line = re.sub(rf"(?<![^\W\d_])(?P<sign>{signs})\s?{_FIGURES}(?P<after>)(?![\w]|[.,]\d)", price, line)
    line = re.sub(rf"{edge}(?P<sign>){_FIGURES}\s?(?P<after>{signs}){letter}", price, line)
    line = re.sub(rf"{edge}{_FIGURES}\s?%", share, line)
    line = re.sub(rf"{edge}%\s?{_FIGURES}", share, line)
    line = re.sub(edge + _FIGURES + end, alone, line)
    if numbers is not None:
        numbers += [word for ch in line for word in found.get(ch, ("", []))[1]]
    line = re.sub("[\ue000-\uf8ff]", lambda m: found[m.group()][0] if m.group() in found else m.group(), line)
    if language == "fi":  # the ending is in the number already
        line = re.sub(rf"{JOIN}(?:st[aä]|een|iin|aan|ään)\b", "", line)
        line = re.sub(r"\b(illalla|iltapäivällä) (asti|saakka|mennessä|alkaen|lähtien)\b", r"\2 \1", line)
    if language == "tr":
        line = re.sub(rf"dört{JOIN}(?=[aeıiuü])", "dörd", line)
    return line.replace(JOIN, "")

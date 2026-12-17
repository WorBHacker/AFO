"""(64.11) The languages a film's narrator may read in: their names, and which of them a text is in, as far as its
letters tell. For the hub and the window; the languages the window itself speaks are another thing (common/i18n.py)."""

from __future__ import annotations

import re
from collections.abc import Iterable

from .i18n import N_, tr

# {code: (the name a model is told, the window's)} - those the narrator's voices read (hub/audio_cpp.py: `languages`),
# the ones most of the voices read first
NAMES: dict[str, tuple[str, str]] = {
    "ru": ("Russian", N_("Русский")), "en": ("English", N_("Английский")), "zh": ("Chinese", N_("Китайский")),
    "es": ("Spanish", N_("Испанский")), "de": ("German", N_("Немецкий")), "fr": ("French", N_("Французский")),
    "pt": ("Portuguese", N_("Португальский")), "it": ("Italian", N_("Итальянский")),
    "ja": ("Japanese", N_("Японский")), "ko": ("Korean", N_("Корейский")), "ar": ("Arabic", N_("Арабский")),
    "my": ("Burmese", N_("Бирманский")), "vi": ("Vietnamese", N_("Вьетнамский")), "el": ("Greek", N_("Греческий")),
    "da": ("Danish", N_("Датский")), "he": ("Hebrew", N_("Иврит")), "id": ("Indonesian", N_("Индонезийский")),
    "km": ("Khmer", N_("Кхмерский")), "lo": ("Lao", N_("Лаосский")), "ms": ("Malay", N_("Малайский")),
    "nl": ("Dutch", N_("Нидерландский")), "no": ("Norwegian", N_("Норвежский")), "pl": ("Polish", N_("Польский")),
    "sw": ("Swahili", N_("Суахили")), "tl": ("Filipino", N_("Тагальский")), "th": ("Thai", N_("Тайский")),
    "tr": ("Turkish", N_("Турецкий")), "fi": ("Finnish", N_("Финский")), "hi": ("Hindi", N_("Хинди")),
    "sv": ("Swedish", N_("Шведский")),
}  # fmt: skip
USUAL = tuple(NAMES)[:10]  # the ones most of the voices read, before the rest in the order of the alphabet
# the letters a text is written in -> the languages it may be in; Latin letters tell nothing
SCRIPTS: tuple[tuple[str, frozenset[str]], ...] = (
    ("Ѐ-ӿ", frozenset({"ru"})),
    ("぀-ヿ", frozenset({"ja"})),
    ("가-힣", frozenset({"ko"})),
    ("一-鿿", frozenset({"zh", "ja"})),
    ("؀-ۿ", frozenset({"ar"})),
    ("֐-׿", frozenset({"he"})),
    ("Ͱ-Ͽ", frozenset({"el"})),
    ("ऀ-ॿ", frozenset({"hi"})),
    ("฀-๿", frozenset({"th"})),
    ("຀-໿", frozenset({"lo"})),
    ("ក-៿", frozenset({"km"})),
    ("က-႟", frozenset({"my"})),
)
# Cyrillic letters Russian does not have -> whose they are: no voice reads these languages, and a Russian reading of
# them is not one
NOT_RUSSIAN = (("[іїєґ]", "uk"), ("ў", "be"), ("[әғқңөұүһ]", "kk"), ("[ђћљњј]", "sr"))  # i18n: keep


# (64.11) the little words of the languages written in Latin letters, and letters of their own: they tell one from
# another
WORDS = {code: frozenset(words.split()) for code, words in {
    "en": "a the and is are of to in for you your we our with from on it its this that at be until or by have an "
          "only all every no not he she they i my as more",
    "de": "der die das und ist sind von zu im für sie ihr wir unser mit aus auf es dieser nicht den dem ein eine "
          "einen einer bei bis oder nur jeden jedem jeder ab zum zur er ich mehr auch wie um",
    "fr": "le la les et est sont de du des pour vous votre nous notre avec dans sur ce cette un une ne pas au aux "
          "plus ou il elle je par tous toute tout chaque dès à en sans qui que jusqu c l d j s qu",
    "es": "a el la los las y es son de del para usted su nuestro nuestra con en este esta un una no al más o él "
          "ella por cada hasta desde sin que todo todos tu está muy lo se como",
    "pt": "o a os as e é são de do da dos das para você seu sua nosso nossa com em no na este esta um uma não ao "
          "mais ou ele ela por cada até desde sem que todo todos está às muito se como qualquer",
    "it": "il lo la gli le e è sono di del della dei per voi tuo tua nostro nostra con in nel questo questa un una "
          "non al più o lui lei da dal dalle alle ogni fino senza che tutto tutti sta qualsiasi si come",
    "nl": "de het en is zijn van voor u uw wij we onze met uit op in dit deze niet een bij tot of alleen elke hij "
          "zij ik meer ook naar je jouw te aan",
    "pl": "i jest są z ze do dla na w we ten ta to nie się od lub on ona każdy każdą każde tylko bez jak nasz nasza "
          "po za oraz o u przy",
    "tr": "ve bir bu şu için ile her en çok daha de da ne mi o biz siz bizim sizin kadar sadece olan gibi var yok",
    "sv": "och är av till för du din vi vår med från på det den detta inte en ett i att som bara varje han hon jag "
          "mer också eller dig varje endast",
    "da": "og er af til for du din vi vores med fra på det den dette ikke en et i at som kun hver han hun jeg mere "
          "også eller dig deres",
    "no": "og er av til for du din vi vår med fra på det den dette ikke en et i å som bare hver han hun jeg mer "
          "også eller deg deres",
    "fi": "ja on ovat sinun meidän kanssa se tämä ei tai vain joka hän minä myös kuin ole mitä niin kun",
    "id": "dan yang di ke dari untuk anda kami kita dengan ini itu tidak atau hanya setiap dia saya lebih juga pada "
          "ada adalah akan bisa",
    "ms": "dan yang di ke dari untuk anda kami kita dengan ini itu tidak atau hanya setiap dia saya lebih juga pada "
          "ada ialah akan boleh",
    "vi": "và là của cho bạn chúng tôi với từ trên này không một trong hoặc chỉ mỗi anh ấy nhiều cũng có được đến",
    "tl": "ang ng sa at ay mga para iyo amin atin kasama mula ito hindi o lamang bawat siya ako mas din na may",
    "sw": "na ya wa kwa ni za la katika yako yetu sisi hii hiyo si au tu kila yeye mimi zaidi pia kutoka hadi",
}.items()}  # fmt: skip
LETTERS = {"de": "ßäöü", "es": "ñ¿¡", "pt": "ãõ", "pl": "ąęłńśźż", "tr": "ığş", "sv": "å", "da": "æø", "no": "æø",
           "fi": "äö", "vi": "ăđơưạảấầẩẫậắằặẹẻẽếềểễệỉịọỏốồổỗộớờởỡợụủứừửữựỳỵỷỹ", "fr": "çœèêë", "it": "òùì"}  # fmt: skip


KIN = (("id", "ms"), ("sv", "da", "no"))  # so near that a short text is either: the first of them is taken


def of(text: str) -> frozenset[str]:
    """The languages a text may be in, told by its letters; empty - they do not tell: Latin ones, or none. A third of
    them is enough: names of brands are in Latin letters whatever the text is in."""
    letters = sum(ch.isalpha() for ch in text)
    for signs, named in SCRIPTS:  # Japanese has its own signs among the Chinese: its own come first
        if letters and len(re.findall(f"[{signs}]", text)) > (0.1 if named == {"ja"} else 0.3) * letters:
            if "ru" in named:
                return next((frozenset({code}) for own, code in NOT_RUSSIAN if re.search(own, text.lower())), named)
            return named
    return frozenset()


def guess(text: str) -> str:
    """(64.11) The language of a text written in Latin letters, by its little words and by letters of its own; '' - they
    do not tell it from another one's."""
    words = re.findall(r"[^\W\d_]+", text.lower())
    marks = {code: sum(word in known for word in words) + sum(text.lower().count(ch) for ch in LETTERS.get(code, ""))
             for code, known in WORDS.items()}  # fmt: skip
    best = max(marks.values())
    likely = [code for code, mark in marks.items() if mark == best]
    if not best or (len(likely) > 1 and not any(set(likely) <= set(kin) for kin in KIN)):
        return ""
    return likely[0]


def one(text: str, chosen: str = "") -> str:
    """The language a text is read in: the one `chosen` for it, else the one its letters tell alone, else - Latin ones -
    its words; '' - not known."""
    if chosen:
        return chosen
    found = of(text)
    if found:
        return "zh" if found == {"zh", "ja"} else next(iter(found)) if len(found) == 1 else ""
    return guess(text)


def of_film(idea: str, lines: Iterable[str], chosen: str = "") -> str:
    """The language a film's narrator reads in: the one `chosen`, else the one its lines are in - told by all of them
    together, a line of three words does not tell -, else the idea's; '' - not known."""
    return one(" ".join(line for line in lines if line), chosen) or one(idea)


def may_be(text: str, language: str) -> bool:
    """Whether a text's letters are those of this language; '' - any."""
    if not language:
        return True
    found = of(text)
    written = frozenset[str]().union(*(named for _signs, named in SCRIPTS))
    return language in found if language in written else not found


def is_other(text: str, language: str, idea: str = "") -> bool:
    """(64.12) Whether a text asked for in this language is surely not in it: its letters are another's, or - Latin both
    - its words are of the language `idea`, the one the person wrote in and a model slips into. Not known - False."""
    if not any(ch.isalpha() for ch in text):
        return False
    if not may_be(text, language):
        return True
    if not language or not idea or idea == language or any({idea, language} <= set(kin) for kin in KIN):
        return False
    return not of(text) and guess(text) == idea


def name(code: str) -> str:
    """A language in the window's words; its code, when it is not one of these."""
    return tr(NAMES[code][1]) if code in NAMES else code


def called(code: str) -> str:
    """A language as a model is told it, in English; '' - not one of these."""
    return NAMES[code][0] if code in NAMES else ""

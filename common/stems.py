"""(84.2) Words' stems for the search of the knowledge base: «договоры», «договора», «договором» are one word to it.
SQLite's own tokenizer knows the stems of English words only. Russian - the Snowball algorithm for Russian (its
regions RV and R2, its endings' groups); English - the plain endings (-s, -es, -ed, -ing, -ly); other words as they
are, lowercased. No library: the whole of it is here."""

from __future__ import annotations

import re

WORD = re.compile(r"[0-9A-Za-zÀ-ÿĀ-žА-Яа-яЁё]+(?:['’][A-Za-z]+)?")
VOWELS = "аеиоуыэюя"

PERFECTIVE_1 = ("вшись", "вши", "в")  # after а or я
PERFECTIVE_2 = ("ившись", "ывшись", "ивши", "ывши", "ив", "ыв")
REFLEXIVE = ("ся", "сь")
ADJECTIVE = ("ими", "ыми", "его", "ого", "ему", "ому", "ее", "ие", "ые", "ое", "ей", "ий", "ый", "ой", "ем", "им",
             "ым", "ом", "их", "ых", "ую", "юю", "ая", "яя", "ою", "ею")  # fmt: skip
PARTICIPLE_1 = ("ем", "нн", "вш", "ющ", "щ")  # after а or я
PARTICIPLE_2 = ("ивш", "ывш", "ующ")
VERB_1 = ("ете", "йте", "ешь", "нно", "ла", "на", "ли", "ем", "ло", "но", "ет", "ют", "ны", "ть", "й", "л", "н")
VERB_2 = ("ейте", "уйте", "ила", "ыла", "ена", "ите", "или", "ыли", "ило", "ыло", "ено", "ует", "уют", "ены", "ить",
          "ыть", "ишь", "ей", "уй", "ил", "ыл", "им", "ым", "ен", "ят", "ит", "ыт", "ую", "ю")  # fmt: skip
NOUN = ("иями", "ями", "ами", "ией", "иям", "ием", "иях", "ев", "ов", "ие", "ье", "еи", "ии", "ей", "ой", "ий", "ям",
        "ем", "ам", "ом", "ах", "ях", "ию", "ью", "ия", "ья", "а", "е", "и", "й", "о", "у", "ы", "ь", "ю",
        "я")  # fmt: skip
SUPERLATIVE = ("ейше", "ейш")
DERIVATIONAL = ("ость", "ост")


def _regions(word: str) -> tuple[int, int]:
    """RV - after the first vowel; R2 - R1 of R1 (R1: after the first non-vowel that follows a vowel)."""
    rv = next((i + 1 for i, ch in enumerate(word) if ch in VOWELS), len(word))

    def r1(start: int) -> int:
        for i in range(start + 1, len(word)):
            if word[i] not in VOWELS and word[i - 1] in VOWELS:
                return i + 1
        return len(word)

    return rv, r1(r1(0) - 1 if r1(0) < len(word) else len(word))


def _cut(word: str, rv: int, endings: tuple[str, ...], after_a: bool = False) -> str | None:
    for ending in endings:
        if word.endswith(ending) and len(word) - len(ending) >= rv:
            if after_a:
                before = len(word) - len(ending) - 1
                if before < rv or word[before] not in "ая":
                    continue
            return word[: len(word) - len(ending)]
    return None


def russian(word: str) -> str:
    word = word.lower().replace("ё", "е")
    if len(word) < 4:  # an abbreviation, a short word: as it is
        return word
    rv, r2 = _regions(word)
    # step 1
    cut = _cut(word, rv, PERFECTIVE_1, after_a=True) or _cut(word, rv, PERFECTIVE_2)
    if cut is not None:
        word = cut
    else:
        word = _cut(word, rv, REFLEXIVE) or word
        adjective = _cut(word, rv, ADJECTIVE)
        if adjective is not None:
            word = _cut(adjective, rv, PARTICIPLE_1, after_a=True) or _cut(adjective, rv, PARTICIPLE_2) or adjective
        else:
            verb = _cut(word, rv, VERB_1, after_a=True) or _cut(word, rv, VERB_2)
            word = verb if verb is not None else (_cut(word, rv, NOUN) or word)
    # step 2
    if word.endswith("и") and len(word) - 1 >= rv:
        word = word[:-1]
    # step 3
    for ending in DERIVATIONAL:
        if word.endswith(ending) and len(word) - len(ending) >= r2:
            word = word[: len(word) - len(ending)]
            break
    # step 4
    if word.endswith("нн"):
        return word[:-1]
    superlative = _cut(word, rv, SUPERLATIVE)
    if superlative is not None:
        word = superlative[:-1] if superlative.endswith("нн") else superlative
    elif word.endswith("ь") and len(word) - 1 >= rv:
        word = word[:-1]
    return word


def english(word: str) -> str:
    word = word.lower().replace("’", "'")
    if word.endswith("'s"):
        word = word[:-2]
    for ending, keep in (("ies", "y"), ("sses", "ss"), ("es", ""), ("s", ""), ("ingly", ""), ("ing", ""),
                         ("edly", ""), ("ed", ""), ("ly", "")):  # fmt: skip
        if (
            word.endswith(ending)
            and len(word) - len(ending) >= 3
            and not word.endswith("ss" if ending == "s" else "\0")
        ):
            word = word[: len(word) - len(ending)] + keep
            break
    if len(word) > 3 and word[-1] == word[-2] and word[-1] not in "lsz":  # running -> runn -> run
        word = word[:-1]
    return word


def stem(word: str) -> str:
    if re.search(r"[а-яё]", word, re.IGNORECASE):
        return russian(word)
    if re.fullmatch(r"[A-Za-z'’]+", word):
        return english(word)
    return word.lower()


def stems(text: str) -> list[str]:
    """Every word of `text` as its stem, in order."""
    return [stem(w) for w in WORD.findall(text)]

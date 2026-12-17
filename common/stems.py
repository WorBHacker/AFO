"""(84.2) Words' stems for the search of the knowledge base: «договоры», «договора», «договором» are one word to it.
SQLite's own tokenizer knows the stems of English words only. Russian - the Snowball algorithm for Russian (its
regions RV and R2, its endings' groups); English - the plain endings (-s, -es, -ed, -ing, -ly); other words as they
are, lowercased. No library: the whole of it is here."""

from __future__ import annotations

import re

# The Russian endings below are Snowball's data for Russian words - kept as written, never translated (i18n: keep).
WORD = re.compile(r"[0-9A-Za-zÀ-ÿĀ-žА-Яа-яЁё]+(?:['’][A-Za-z]+)?")  # i18n: keep
VOWELS = "аеиоуыэюя"  # i18n: keep


def _endings(words: str) -> tuple[str, ...]:
    return tuple(words.split())


PERFECTIVE_1 = _endings("вшись вши в")  # i18n: keep - after а or я
PERFECTIVE_2 = _endings("ившись ывшись ивши ывши ив ыв")  # i18n: keep
REFLEXIVE = _endings("ся сь")  # i18n: keep
ADJECTIVE = _endings(
    "ими ыми его ого ему ому ее ие ые ое ей ий ый ой ем им ым ом их ых ую юю ая яя ою ею"  # i18n: keep
)
PARTICIPLE_1 = _endings("ем нн вш ющ щ")  # i18n: keep - after а or я
PARTICIPLE_2 = _endings("ивш ывш ующ")  # i18n: keep
VERB_1 = _endings("ете йте ешь нно ла на ли ем ло но ет ют ны ть й л н")  # i18n: keep
VERB_2 = _endings(
    "ейте уйте ила ыла ена ите или ыли ило ыло ено ует уют ены ить ыть ишь ей уй ил ыл"  # i18n: keep
    " им ым ен ят ит ыт ую ю"  # i18n: keep
)
NOUN = _endings(
    "иями ями ами ией иям ием иях ев ов ие ье еи ии ей ой ий ям ем ам ом ах ях ию ью ия ья"  # i18n: keep
    " а е и й о у ы ь ю я"  # i18n: keep
)
SUPERLATIVE = _endings("ейше ейш")  # i18n: keep
DERIVATIONAL = _endings("ость ост")  # i18n: keep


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
                if before < rv or word[before] not in "ая":  # i18n: keep
                    continue
            return word[: len(word) - len(ending)]
    return None


def russian(word: str) -> str:
    word = word.lower().replace("ё", "е")  # i18n: keep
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
    if word.endswith("и") and len(word) - 1 >= rv:  # i18n: keep
        word = word[:-1]
    # step 3
    for ending in DERIVATIONAL:
        if word.endswith(ending) and len(word) - len(ending) >= r2:
            word = word[: len(word) - len(ending)]
            break
    # step 4
    if word.endswith("нн"):  # i18n: keep
        return word[:-1]
    superlative = _cut(word, rv, SUPERLATIVE)
    if superlative is not None:
        word = superlative[:-1] if superlative.endswith("нн") else superlative  # i18n: keep
    elif word.endswith("ь") and len(word) - 1 >= rv:  # i18n: keep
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
    if re.search(r"[а-яё]", word, re.IGNORECASE):  # i18n: keep
        return russian(word)
    if re.fullmatch(r"[A-Za-z'’]+", word):
        return english(word)
    return word.lower()


def stems(text: str) -> list[str]:
    """Every word of `text` as its stem, in order."""
    return [stem(w) for w in WORD.findall(text)]

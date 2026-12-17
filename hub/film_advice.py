"""What the director advises of a film before its storyboard is written (64.12): how long it should be, the shape of its
frame, the narrator's voice, its music, its subtitles, and the idea told fuller - each with a word why.

The person has said first whether the film is heard and in what language; the rest they may say themselves or take from
this advice, a part at a time. The film's length is any number of seconds (common/picture_sizes.py, FILM_SECONDS), and 0
leaves it to the director: the same question is asked before the storyboard then (hub/director.py: `advise`, `write`).

A length is not the model's alone: the hours and prices of the idea take as long as the narrator's language takes to say
them, and a film shorter than that loses its last words (`least`). An idea told fuller keeps every number it had and has
no new one: a price nobody named is not advised (`reader`).
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Callable
from typing import Any

from common import spoken, tongues
from common.i18n import language, tr
from common.picture_sizes import FILM_SECONDS

from . import audio_cpp, film_prompts, hearing

ASPECTS = ("length", "shape", "voice", "music", "subtitles", "idea")
SHAPES = ("tall", "wide", "square")
WHY_CHARS = 110
MUSIC_CHARS = 400
IDEA_CHARS = 1200
USUAL_S = 15  # a film's length when neither the person nor the director has said one
# How much longer than its numbers alone a film is: the words around each, and the first words, which have none. The
# coffee shop's film (two hours and a price, 9 s; the stand, 2026-12-13) was a second short in Greek and in Danish
AROUND_S, BEFORE_S = 1.2, 2.5
# the narrator's voices as the director is told them: a name says nothing of one, the pitch of its clip does
VOICES = {"ryan": "a man, low", "dylan": "a man", "uncle_fu": "a man, older", "aiden": "a man, young",
          "eric": "a man, high", "serena": "a woman, low", "sohee": "a woman", "vivian": "a woman, bright",
          "ono_anna": "a woman, light"}  # fmt: skip

SYSTEM = """You are the director of a short video. A person has an idea for one; nothing is written or filmed yet. Say \
how you would make it: they read your advice and take what they like of it.

You get the idea, what the person has settled already and what is known of the work. For each thing in the form give \
your choice and, in "why", the reason - one short phrase in {tongue}, four to twelve words, about this film and not \
about films in general.

{rules}

Answer with the JSON object only: {form}"""  # i18n: keep
RULES = {
    "length": '- "length": whole seconds, {low} to {high}. As long as the idea needs and no longer. Count the scenes '
              "it takes - one action each, 2 to 5 seconds{words} - and add them up. One thing shown well is 8 to 15 "
              "seconds, an advert with a few facts 15 to 30, a story with turns 30 to 60 and more.",
    "shape": '- "shape": "tall" for a phone - stories, reels, shorts, a messenger; "wide" for a computer, a TV, a web '
             'page; "square" for a feed or a shop\'s card. Go by where the idea says the film is shown; if it does not '
             "say, by what is in the frame: a standing person is tall, a street is wide.",
    "voice": '- "voice": the narrator\'s voice that suits the film, by its id: {voices}.',
    "music": '- "music": the film\'s music in English, one sentence - the genre, the instruments, the mood, the tempo; '
             'no vocals; "said" - the same in {tongue}. "" in both when the film is better without music.',
    "subtitles": '- "subtitles": true when the narrator\'s words should also be seen in the picture - for a phone, '
                 "where films are watched with the sound off; false when they would spoil a quiet picture.",
    "idea": '- "idea": the person\'s idea told fuller, for the storyboard to be written from - in the language it is '
            "written in, two to four sentences: who or what is in the frame, where, the light, the mood, what changes "
            "from the beginning to the end. Keep all it says: every name, price, hour and number as it is. Invent no "
            "price, hour, name or promise. Put nothing to be read into the frame, no sign, price tag, board or words "
            "that appear: {writing}.{told}" ' "" when the idea says all this already.',
}  # fmt: skip
TOLD = " The prices, hours and names are what the narrator says: write them so."
VALUES = {"length": "<whole seconds>", "shape": '"tall" | "wide" | "square"', "voice": '"<one of the ids>"',
          "music": '"...", "said": "..."', "subtitles": "true | false", "idea": '"..."'}  # fmt: skip
# a number of a text as it is written: 19:30, 2,50, 1 900 - and not «19:30, 3», which are two
NUMBER = re.compile(r"\d+(?:[:.,]\d+|[ \u00a0]\d{3}(?!\d))*")


def aspects(found: dict[str, Any]) -> tuple[str, ...]:
    """What is advised of a film: nothing of a voice or subtitles of one without a narrator, nor of music of a silent
    one."""
    heard = bool(found["voice"] or found["sound"] or found["music"])
    asked = {"voice": bool(found["voice"]), "subtitles": bool(found["voice"]), "music": heard}
    return tuple(a for a in ASPECTS if asked.get(a, True))


def said_s(text: str, tongue: str, cps: float) -> float:
    """How many seconds a narrator needs for the numbers of a text - its hours, prices, dates, phones -, in their own
    words of the language `tongue`; `cps` - how many of its characters a second are read."""
    long = 0.0
    for number in NUMBER.findall(text):
        words = spoken.in_words(number, tongue)
        long += len(words) if words != number else spoken.letters(number) * spoken.rate(tongue)
    return long / cps


def least(found: dict[str, Any], tongue: str, cps: float) -> int:
    """The shortest the film may be for its narrator to say the idea's numbers to the end; FILM_SECONDS' least without
    a narrator, or without numbers."""
    said = said_s(found["idea"], tongue, cps) if found["voice"] else 0.0
    around = AROUND_S * len(NUMBER.findall(found["idea"])) + BEFORE_S
    return min(FILM_SECONDS[1], max(FILM_SECONDS[0], math.ceil(said + around) if said else 0))


def usual(shortest: int) -> int:
    """The length of a film nobody has said one for."""
    return max(USUAL_S, shortest)


def question(found: dict[str, Any], *, tongue: str, cps: float, pace: float | None,
             photo: bool) -> tuple[str, str, str]:  # fmt: skip
    """What the director is asked: (system, prompt, form). `tongue` - the language the narrator reads in, `cps` - its
    characters a second, `pace` - how many seconds of work a second of film takes on this computer; None - not known."""
    asked = aspects(found)
    voices = "; ".join(f'"{k}" - {VOICES.get(k, "the user's own voice")}' for k in audio_cpp.voices())
    words = ", no shorter than its line of the narrator is read" if found["voice"] else ""
    window = hearing.TONGUES.get(language(), "English")
    rules = "\n".join(RULES[a].format(low=FILM_SECONDS[0], high=FILM_SECONDS[1], words=words, voices=voices,
                                      tongue=window, writing=film_prompts.NO_WRITING,
                                      told=TOLD if found["voice"] else "") for a in asked)  # fmt: skip
    form = "{" + ", ".join(f'"{a}": {{"value": {VALUES[a]}, "why": "..."}}' for a in asked) + "}"
    if found["voice"]:
        speaks = tongues.called(tongue)
        heard = "It has a narrator" + (f", who speaks {speaks}" if speaks else "") + (
            f": about {cps:.0f} characters a second" if cps >= 1 else "") + "."  # fmt: skip
        if (numbers := said_s(found["idea"], tongue, cps)) >= 1:
            heard += f" The hours, prices and other numbers of the idea alone take {numbers:.0f} seconds to say."
    elif found["sound"] or found["music"]:
        heard = "It has no narrator: the sounds of its scenes, and music if it is better with it."
    else:
        heard = "It is silent."
    known = [heard]
    if found["seconds"]:
        known.append(f"The person thinks of {found['seconds']} seconds: keep to it if the idea fits it well.")
    if pace:
        known.append(f"On this computer a second of film takes about {max(pace / 60, 0.1):.1f} minutes of filming: no "
                     "scene more than the film needs.")  # fmt: skip
    known.append("The product's photo is attached: the film begins with it." if photo else "There is no photo.")
    prompt = (f"<idea>\n{found['idea']}\n</idea>\n" + "\n".join(known)
              + "\nGive your advice. Answer with the JSON only.")  # fmt: skip
    return SYSTEM.format(tongue=window, rules=rules, form=form), prompt, form


def _digits(text: str) -> list[str]:
    """The numbers of a text, each as its digits, whatever the order it has them in and however it spaces their
    thousands: an idea told fuller has the same ones."""
    return sorted(re.findall(r"\d+", re.sub(r"(?<=\d)[ \u00a0](?=\d{3}\b)", "", text)))


def reader(found: dict[str, Any], *, shortest: int) -> Callable[[str], dict[str, Any] | None]:
    """What reads the answer: {advice: {aspect: {value, why}}} - those of `aspects` it gave a fit value for, the music's
    with `said` too: the same in the window's language, the value is English as its model wants it; None - no
    JSON or no length in it, asked again. The length is brought within a film's, and up to `shortest` (`least`); a why
    that is not in the window's language is not shown; an idea with a number lost or a new one is not advised."""

    def value_of(aspect: str, value: Any) -> Any:
        if aspect == "length":
            try:
                return min(FILM_SECONDS[1], max(FILM_SECONDS[0], round(float(value))))
            except TypeError, ValueError, OverflowError:
                return None
        if aspect == "subtitles":
            return value if isinstance(value, bool) else None
        said = " ".join(str(value if value is not None else "").split())
        if aspect == "shape":
            return said if said in SHAPES else None
        if aspect == "voice":
            return said if audio_cpp.known(said) else None
        if aspect == "music":
            return said[:MUSIC_CHARS]
        same = _digits(said) == _digits(found["idea"]) and tongues.may_be(said, tongues.one(found["idea"]))
        return said if said and same and said != " ".join(found["idea"].split()) and len(said) <= IDEA_CHARS else None

    def read(answer: str) -> dict[str, Any] | None:
        start, end = answer.find("{"), answer.rfind("}")
        try:
            data = json.loads(answer[start : end + 1]) if 0 <= start < end else None
        except json.JSONDecodeError:
            return None
        if not isinstance(data, dict):
            return None
        advice: dict[str, dict[str, Any]] = {}
        for aspect in aspects(found):
            said = data.get(aspect)
            said = said if isinstance(said, dict) else {"value": said}
            if (value := value_of(aspect, said.get("value"))) is None:
                continue
            why = " ".join(str(said.get("why") or "").split()).rstrip(".")
            if len(why) > WHY_CHARS:  # cut by a whole word
                why = why[:WHY_CHARS].rsplit(" ", 1)[0] + "…"
            advice[aspect] = {"value": value, "why": why if why and hearing.in_tongue(why) else ""}
            shown = " ".join(str(said.get("said") or "").split())
            if aspect == "music" and value and shown and hearing.in_tongue(shown):
                advice[aspect]["said"] = shown[:MUSIC_CHARS]
        if "length" not in advice:
            return None
        if advice["length"]["value"] < shortest:
            advice["length"] = {"value": shortest, "why": tr("короче диктор не успеет сказать часы и цены до конца")}
        return {"advice": advice}

    return read


def length_of(advice: dict[str, Any], idea: str) -> int:
    """The length advised for this idea, or for the one it was told fuller as; 0 - none was."""
    ideas = (advice.get("of"), (advice.get("idea") or {}).get("value"))
    return int((advice.get("length") or {}).get("value") or 0) if idea in ideas else 0

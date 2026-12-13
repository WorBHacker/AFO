"""A scene's sound heard and judged (stage 53.13). The listener (hub/sound.py, `listen`) names what sounds in it -
AudioSet's labels, each with how sure it is; ffmpeg measures where its energy lies (hub/ffmpeg.py, `bands`); the
director's model says whether what is heard is what the scene asks for, and names it in the film's language
(`question`, `reader` - asked through Judge.complete). `verdict` puts the three together: what is heard, why it is
not right ('' - it is), and a mark by which the takes of one sound are compared.

Why two measures (53.10, the user's ear: «дождь как из старой советской динамики»): the listener says *what*
sounds, not how - the video model's rain, with nothing above 8 kHz, was «Rain on surface» to it, and a hum under
800 Hz a «Thunderstorm» with rain. The numbers (53.12, the stand): of what lies above 100 Hz the video model's rain
had 0.010 and 0.022 above 8 kHz, the rain the engine of sound makes 0.04-0.12; a thunder has nothing above 1 kHz
whoever makes it - a thunder is so.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

from common.i18n import language, tr

# AudioSet's names of what is a broad noise by its nature - rain, water, wind, steam: without its top it is not that
BROAD = frozenset({
    "Rain", "Raindrop", "Rain on surface", "Water", "Stream", "Waterfall", "Ocean", "Waves, surf", "Wind",
    "Wind noise (microphone)", "Rustling leaves", "Fire", "Crackle", "Steam", "Hiss", "Spray", "Pour",
    "Trickle, dribble", "Splash, splatter", "Drip", "Gurgling", "Slosh", "Gush", "Boiling", "Sizzle",
    "Frying (food)", "White noise", "Pink noise", "Static", "Applause", "Liquid", "Fill (with liquid)",
})  # fmt: skip
# ...and of what is low by its nature: nothing above 1 kHz in it is no fault
LOW = frozenset({
    "Thunder", "Thunderstorm", "Rumble", "Explosion", "Boom", "Engine", "Idling", "Engine starting",
    "Heavy engine (low frequency)", "Medium engine (mid frequency)", "Vehicle", "Car", "Truck", "Bus",
    "Motor vehicle (road)", "Traffic noise, roadway noise", "Train", "Rail transport", "Subway, metro, underground",
    "Aircraft", "Aircraft engine", "Fixed-wing aircraft, airplane", "Boat, Water vehicle", "Ship", "Motorcycle",
    "Heart sounds, heartbeat", "Heart murmur", "Bass drum", "Hum", "Mains hum",
})  # fmt: skip
# (64.3; DirectorIssues, problem 272) ...and of what has little top by its nature, though it is no rumble: waves far
# off, a blow on wood. Named by the listener surely - SURELY, its surest name - it is what it is: its highs are not
# counted. The stand: good waves 0.76-0.90 and knocks 0.83-0.93 were called «глухо» and «гул» six times of six; the
# dull rains the measure is for (53.12) come at 0.22-0.54
MUFFLED = frozenset({
    "Ocean", "Waves, surf", "Knock", "Door", "Slam", "Thump, thud", "Thunk", "Tap", "Wood", "Hammer", "Chop",
    "Chopping (food)", "Bouncing", "Basketball bounce", "Cupboard open or close", "Drawer open or close",
})  # fmt: skip
SURELY = 0.6
# (64.9, the live film) ...and what was asked for as a low sound: «a slow drone hum» came out as one, and was made anew
# three times for having no highs
DEEP = re.compile(r"\b(deep|hum(s|ming)?|drones?|rumbl\w*|(sub-?)?bass|thunder\w*|heart ?beats?|engines?|"
                  r"гул\w*|рокот\w*|бас(а|ы|ов\w*)?|гром(а|ом)?|сердцебиени\w*)\b", re.I)  # i18n: keep  # fmt: skip
# (64.10; DirectorIssues, problem 281) what crackles by its nature: asked for, its crackle is no fault
CRACKLY = re.compile(r"\b(fires?|flames?|campfire|bonfire|candles?|crackl\w*|sizzl\w*|fr(y|ies|ied|ying)|sparks?|"
                     r"static|applause|clap\w*|typing|keyboards?|gravel|fireworks?|popcorn|crunch\w*|vinyl|hail\w*|"
                     r"кост[её]?р\w*|огон\w*|огн\w*|плам\w*|треск\w*|потреск\w*|клавиатур\w*|аплодисмент\w*|"
                     r"салют\w*|гравии?\w*|град(а|ом)?)\b", re.I)  # i18n: keep  # fmt: skip
CRACKLE = 0.4  # a sound with more of its top in short bursts (ffmpeg.crackle) crackles
SURE = 0.2  # a label the listener is at least this sure of is heard
AIR = 0.03  # a broad noise with less of its energy above 8 kHz sounds as from an old loudspeaker
MID = 0.05  # a sound with less above 1 kHz is a hum
TOLD = 5  # the labels shown to the director's model, and - when it does not answer - the first two to the user
FITS = 2  # a sound's mark (`verdict`) below this: the director's model said it is not what the scene asks for
HEARD_CHARS, WHY_CHARS = 80, 160

SYSTEM = """You check the sound of one scene of a short video. A sound classifier has listened to it and named \
what it hears: AudioSet labels, each with how sure it is, 0 to 1. You get what the scene shows, what it was asked \
to sound like, and the labels.

Does the sound fit? It fits when the main thing asked for is heard: one of the surer labels names it or its close \
kin (rain - rain on surface, raindrop, water; footsteps - walk, run, shuffle; a car - vehicle, engine, traffic \
noise). A classifier is never sure of everything: a second thing that was asked for and is not among the labels \
does not make the sound wrong. It does not fit when the surest labels name another thing than was asked for - \
music or speech where none was asked, an engine instead of rain - or silence.

Answer with the JSON object only: {form}"""  # i18n: keep
FORM = ('{{"fits": true | false, "heard": "<what is heard: two to five words, in {tongue}>", "why": "<when it does '
        'not fit: one short phrase in {tongue} - what was asked for and what is heard instead; else empty>"}}'
        )  # fmt: skip
# (53.16, the live film) told «in the language of what the scene shows», the model named one sound of eight in
# English: the window's language is named to it
TONGUES = {"ru": "Russian", "en": "English"}

Labels = list[tuple[str, float]]


def _names(code: str) -> dict[str, str]:
    """AudioSet's names in a language - hub/audioset_<code>.json, the listener's name to that language's; {} - no
    such table, or it cannot be read."""
    try:
        found = json.loads(Path(__file__).with_name(f"audioset_{code}.json").read_text(encoding="utf-8"))
    except OSError, ValueError:
        return {}
    return found if isinstance(found, dict) else {}


# (63.2е; DirectorIssues: problem 23, recommendation Ш) the listener names what it hears in English - AudioSet's 527
# names. With no director's model to say it in the film's language a scene's card said «Слышно: Rain on surface,
# Rain». The names a film meets are in Russian here, read once; a name the table lacks stays AudioSet's own
NAMES = {"ru": _names("ru")}


def named(label: str) -> str:
    """One of the listener's names in the window's language; AudioSet's own where there is no other."""
    return NAMES.get(language(), {}).get(label, label)


def heard_words(labels: Labels) -> str:
    """What the listener heard, in words, when no model names it: its two surest names, each once."""
    return ", ".join(dict.fromkeys(named(name) for name, _sure in labels[:2]))


def in_tongue(words: str) -> bool:
    """(63.8, the live film) Whether the model's words are in the window's language: a model on this computer
    named one sound of four in English though told the language. Russian is known by its letters; of another
    language nothing is asked. (64.9) One broke into Chinese in the middle of a Russian sentence: neither language of
    the window has a hieroglyph."""
    if language() in TONGUES and re.search("[\u3040-\u9fff\uac00-\ud7af]", words):
        return False
    return language() != "ru" or bool(re.search("[а-яё]", words.lower()))  # i18n: keep


def crackles(bands: dict[str, float] | None, asked: str = "") -> bool:
    """(64.10) Whether a sound crackles where what was asked for does not."""
    return bool(bands) and bands.get("crackle", 0.0) >= CRACKLE and not CRACKLY.search(asked)


def fault(labels: Labels, bands: dict[str, float] | None, asked: str = "") -> str:
    """Why a sound is not right by its measure alone, in the user's words; '' - nothing is found. `asked` - the words
    it was made by: one asked for as a low sound (DEEP) is no hum by mistake."""
    if bands is None or (labels and labels[0][0] == "Silence"):
        return tr("тишина")
    if crackles(bands, asked):
        return tr("треск")
    first = labels[0][0] if labels else ""
    if first in MUFFLED and labels[0][1] >= SURELY:
        return ""
    if any(name in BROAD and sure >= SURE for name, sure in labels) and bands["air"] < AIR:
        return tr("глухо, как из старого динамика: нет верхних частот")
    if bands["mid"] < MID and first not in LOW and not DEEP.search(asked):
        return tr("глухой гул: выше 1 кГц ничего нет")
    return ""


def question(scene: dict[str, Any], labels: Labels) -> tuple[str, str, str]:
    """What the director's model is asked of a scene's sound: (system, prompt, form)."""
    listed = "\n".join(f"- {name}: {sure:.2f}" for name, sure in labels[:TOLD]) or "- nothing"
    prompt = (f"<scene>\nWhat it shows: {scene.get('words') or scene.get('prompt') or ''}\n"
              f"Asked to sound like: {scene['sound_words']}\n</scene>\n<heard>\n{listed}\n</heard>\n"
              "Does the sound fit? Answer with the JSON only.")  # fmt: skip
    form = FORM.format(tongue=TONGUES.get(language(), "English"))
    return SYSTEM.format(form=form), prompt, form


# (63.2к; DirectorIssues: problem 44, recommendation П2) the models of sound were taught on English: a description
# written in another language is put into English before the engine gets it
ENGLISH_SYSTEM = """You put a short description of a sound or of music into English, for a model that makes sound \
from English words. Keep what it says and how long it is: a phrase or a sentence - what is heard and how. No \
quotes, no notes of your own. What is in English already comes back as it is.

Answer with the JSON object only: {form}"""  # i18n: keep
ENGLISH_FORM = '{"english": "<the description in English>"}'
ENGLISH_KINDS = {"music": "music: its genre, instruments, mood, tempo", "sound": "a sound: what is heard in a scene"}


def foreign(text: str) -> bool:
    """Whether a description is not English, as far as its letters tell: it has letters past the Latin ones -
    Cyrillic, Greek, Chinese... A language written in Latin letters is taken as it is."""
    return any(ch.isalpha() and ord(ch) > 0x24F for ch in text)


def english_question(text: str, kind: str) -> tuple[str, str, str]:
    """What the director's model is asked to put a description into English: (system, prompt, form). `kind` -
    "music" or "sound"."""
    prompt = (f"<description of=\"{ENGLISH_KINDS.get(kind, ENGLISH_KINDS['sound'])}\">\n{text}\n</description>\n"
              "Put it into English. Answer with the JSON only.")  # fmt: skip
    return ENGLISH_SYSTEM.format(form=ENGLISH_FORM), prompt, ENGLISH_FORM


def english_reader(limit: int) -> Callable[[str], dict[str, Any] | None]:
    """What reads that answer: {english} - `limit` characters at most; None - no such thing in it, or it is not in
    English still: asked again."""

    def read(answer: str) -> dict[str, Any] | None:
        start, end = answer.find("{"), answer.rfind("}")
        try:
            data = json.loads(answer[start : end + 1]) if 0 <= start < end else None
        except json.JSONDecodeError:
            data = None
        said = " ".join(str(data.get("english") or "").split())[:limit] if isinstance(data, dict) else ""
        return {"english": said} if said and not foreign(said) else None

    return read


def reader() -> Callable[[str], dict[str, Any] | None]:
    """What reads the answer: {fits, heard, why}; None - not a verdict, asked again."""

    def read(answer: str) -> dict[str, Any] | None:
        start, end = answer.find("{"), answer.rfind("}")
        try:
            data = json.loads(answer[start : end + 1]) if 0 <= start < end else None
        except json.JSONDecodeError:
            data = None
        if not isinstance(data, dict) or not isinstance(data.get("fits"), bool):
            return None
        return {"fits": data["fits"], "heard": " ".join(str(data.get("heard") or "").split())[:HEARD_CHARS],
                "why": " ".join(str(data.get("why") or "").split())[:WHY_CHARS]}  # fmt: skip

    return read


def hums(labels: Labels, bands: dict[str, float] | None, asked: str = "") -> bool:
    """(64.3) Whether a faulty sound is a hum, or silence, and nothing else: the model that made it makes the next take
    no better, whatever the seed - two such takes are enough."""
    return bool(fault(labels, bands, asked)) and (bands is None or bands["mid"] < MID)


def verdict(labels: Labels, bands: dict[str, float] | None, said: dict[str, Any] | None,
            asked: str = "") -> dict[str, Any]:  # fmt: skip
    """A sound's verdict: {heard - what sounds in it, in words; bad - why it is not right, '' - it is; mark - the
    higher the better: a take that fits is over one that does not, and of two alike the one without a fault of
    its measure; (64.3) hum - it is a hum, or silence, and nothing else: the same model makes the next take no better;
    (64.10) crackle - it crackles, and is not to be heard whatever it is}.
    `said` - the director's model's answer; None - it was not asked or did not answer: the listener's
    own labels are the words, and only the measure can find a fault."""
    measured = fault(labels, bands, asked)
    # words of the model's that are not in the window's language are not shown: the listener's own names are
    told = {k: v for k, v in (said or {}).items() if k in ("heard", "why") and v and in_tongue(v)}
    heard = told.get("heard") or heard_words(labels) or tr("тишина")
    wrong = said is not None and not said["fits"]
    bad = (told.get("why") or tr("слышно не то, что в описании")) if wrong else measured
    fits = 1 if said is None else 2 if said["fits"] else 0
    return {"heard": heard, "bad": bad, "mark": 2 * fits + (not measured),
            "hum": hums(labels, bands, asked), "crackle": crackles(bands, asked)}  # fmt: skip

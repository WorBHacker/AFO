"""«Режиссёр» (stage 50): a film made of scenes. The user gives an idea, a length and the product's photo; a model
writes the storyboard - the scenes, each with its words and its prompt; the Studio's video model films them one
after another, a scene going on from the last frame of the one before; ffmpeg joins them into one MP4.

A film and its scenes are rows (films, film_scenes); a scene's clip is a job of the Studio (visual_jobs). The files
lie in data/media: the photo (film-<id>-photo-<x>.png, a new name each time it is changed), the clips (their jobs'),
the joined film (film-<id>-<x>.mp4, a new name each time it is joined) - the cleanup of old pictures leaves them
alone while the film is there (`kept`, hub/retention.py).

The look (stage 51): each scene filmed is shown to the director's model - six frames of the take and the product's
photo; a take with a plain fault (the wrong product, no motion, parts out of number or place, distortions, drifted
colours, not the scene) is filmed anew by the prompt the look writes - twice a scene at most, within the shooting's
own limits. A look that does not come out stops no film; (М4) one the model says nothing of in time, or not in the
form asked, leaves that scene alone not looked at - two such in a row, the rest.

Sound (stage 52): a film whose video model films with sound (hub/visual.py) has its own switch; the director is
asked what is heard in each scene, a scene is filmed with it, and the joined film keeps the scenes' sound.

Added sound (stage 53; hub/sound.py): a film may have a narrator (`voice`: the director writes each scene's line,
`say`), music (`music`: made by its description, or the user's own file) and - for scenes filmed without sound -
the scenes' sounds made by their descriptions. They are made when the film is joined, each piece kept as a file
beside the film (film-<id>-say-…, -music-…, -fx-…) and made anew only when its words change, and mixed into the
joined MP4: the narrator's line at the beginning of its scene, the rest quieter under it (`ffmpeg.dub`).

Heard (53.13; hub/hearing.py): with the listener installed a scene's made sound is heard before it goes into the
film - what sounds in it, where its energy lies, whether that is what the scene asks for (the director's model's
word) - and one that is not right is made again, three takes at most, the best kept; what was heard is the
scene's (`heard`). (53.14, the user's word: «заменять самому») The sound the video model filmed is heard too - once
the scene is filmed, so its card says what sounds in it, or when the film is joined; one that is not right gives
way to a made one, when that came out better: in the film the scene's own sound is silent there.

Described (64.0; hub/film_prompts.py): a video model taught on long captions gets a full description of each scene,
written by a question of its own - with the frame the scene begins with before the director's eyes: the product's
photo, once the storyboard is there; the last frame of the scene before, right before the scene is filmed. One that
does not come out stops nothing: the scene is filmed by the storyboard's short prompt, and the film says so.

Speaks (57.4; hub/enhance.py, «Губы под голос»): a scene marked «говорит в кадре» has its narrator's line said by the
person in its frame - when the film is joined, the scene's clip goes through MuseTalk before the joining, a job of
the Studio's in turn with the rest, the line placed where it is said in the film; the clip keeps its own sound, the
line is mixed in with the others. The clip so made is the scene's (`lips`) while its clip and its line stay.

«Авто» (64.2; hub/film_models.py): which models make the film - where the person has not said and more than one on this
computer can, the director's model chooses before the storyboard is written, with a word why; it does not answer - the
hub's rule does. What is taken is kept with the film (`chosen`) until the storyboard is written anew.

Advised (64.12; hub/film_advice.py): before the storyboard the director may be asked how it would make the film - how
long, in what frame, with what voice and music, the idea told fuller -, and the person takes what they like of it
(`advise`, films.advice). A film's length is any number of seconds; 0 - the director says it when the storyboard is
written, and the scenes are made to come to the length exactly (`stretched`).
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import functools
import hashlib
import itertools
import json
import logging
import os
import re
import shutil
import sqlite3
import tempfile
import threading
import time
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, NamedTuple

from common import figures as numerals
from common import spoken, tongues
from common.i18n import N_, decimal, language, tr
from common.picture_sizes import (
    FILM_SECONDS,
    SECONDS,
    can_film,
    clip_of,
    film_model,
    frames_for,
    scene_modes,
    video_size,
)

from . import audio_cpp, enhance, ffmpeg, film_advice, film_models, film_prompts, hearing, model_settings, paces, visual
from .db import Database, utc_now
from .events import EventBus
from .gpu_card import MAC
from .judge import Judge, JudgeError
from .sound import Ask, Sound, SoundError, not_here, seconds_of

log = logging.getLogger(__name__)

ROLE = "director"  # the role of the model that writes storyboards (model_settings.ROLES)
SCENE_S = (1.0, SECONDS[1])  # a scene's length, seconds
FILM_S = FILM_SECONDS  # a film's length, seconds
SCENES = (1, int(FILM_S[1] / SCENE_S[1]) + 12)  # a film's scenes, at least and at most: the longest in short ones too
FADE_S = (0.0, 1.0)  # a cross-fade at each joint of the joined film
NEAR = 0.2  # a storyboard this far from the length asked is asked again, once
WRITE_TIMEOUT_S = 180.0  # one answer of the director's: the storyboard of a minute, a longer one's as much longer
ADVICE_TIMEOUT_S = 120.0  # (64.12) its advice: a model on this computer is loaded first
PICK_TIMEOUT_S = 120.0  # (64.2) its word on which models make the film: a model on this computer is loaded first
TEXT_CHARS = {"prompt": 2000, "words": 400, "say": 400, "appearance": 800}


class Limits(NamedTuple):
    """How long a film may be here: its scenes, a scene's seconds, its own."""

    scenes: tuple[int, int]
    scene_s: tuple[float, float]
    film_s: tuple[int, int]


USUAL = Limits(SCENES, SCENE_S, FILM_S)
# a Mac's chip (64.8; measured 2026-12-13, Apple M1 Pro): a scene of 2 s takes 3 minutes with the small decoder - and
# 35 with a VAE on the processor, a film of those is refused in words (M3.1). A longer scene was not measured there
CHIP = Limits((1, 4), (SCENE_S[0], visual.MAC_VIDEO_S), (FILM_S[0], int(4 * visual.MAC_VIDEO_S)))
MAC_FILM_WORDS = N_("фильм на Mac снимает модель видео с быстрым декодером, а у этой его нет — по полчаса на сцену. "
                    "Добавьте его: «Установка моделей» → «Установки» → «Снимать быстрее»")  # fmt: skip
MAC_LONG_WORDS = N_("на Mac — ролик до {film} с: до {scenes} сцен по {scene} с. Выберите длину короче и соберите "
                    "сценарий заново")  # fmt: skip
# what a chat waits for while the card is the film's, scene after scene (50.7); a Mac's chip in its own words (M3.1)
FILM_WORDS = (N_("графика чипа снимает фильм — ответ начнётся после него; «Стоп» в Студии её освободит") if MAC else
              N_("видеокарта снимает фильм — ответ начнётся после него; «Стоп» в Студии её освободит"))  # fmt: skip
SYSTEM = """You are the director of a short product video. You get an idea, the length of the film and - when one is \
attached - a photo of the product. Write the storyboard: the scenes in order. A video model films each scene from \
your prompt, a few seconds each; the scenes are then joined into one film.

How a scene may begin (its "mode"):
{modes}

Rules:
- Each scene is {low:g} to {high:g} seconds long; together they are the length asked for.{most}
- "prompt": English, one paragraph. Begin with the motion: who or what moves and how, concretely, in the present \
tense. Then the camera (slow push in, orbit, pull back, tracking beside the subject...), the light, the style - \
briefly. Describe the product as the photo shows it; invent no text, logos or labels on it.
- One action a scene, exactly. When the idea has two things happening (a blink and a turn, a pour and a lift), \
give each a scene of its own: a video model asked for two in one take does neither well.
- Name the parts that must keep their number, shape and place ("the three marks, evenly spaced around the \
centre") and say that they keep them - a video model left to itself adds, drops and bends them.
- Small intricate things - a pattern of marks, gears, lettering - break first. When the idea is not about their own \
motion, let them rest where they are and move the camera or the light. When it is, give that motion a scene of its \
own: slow, one way, the camera holding on it, everything else in its place. Hands in the middle of something go on \
with it: asked to hold still, a video model puts the thing down.
- A scene that begins with a picture ("picture", "continue", "frames"): the video model sees that frame already - \
do not spend the prompt retelling what it shows, say what happens next. A crisp picture described by its looks \
alone stays a still picture.
- Something must visibly move in every scene. Do not write "static" or "still" in a scene whose subject moves: \
the camera follows, tracks or holds on the subject.
- Write only what is seen, never what is not: a video model films the words "no zoom" as a zoom, and "no mark \
appears" as marks appearing.
- Build no scene on something to be read and put no words or figures into a prompt: {writing}.{told} Show what they \
are about - the thing itself, a door that opens, the morning light. A sign the idea wants seen all the same stays \
small, in the background; lettering on the product's photo stays as the photo has it.
- "words": one short sentence saying what happens in the scene, in the language of the idea - the user reads it.
{sound}{say}- Keep the product the same from scene to scene: the same thing, the same colours, the same place \
unless the idea moves it.
{chain}{music}
Answer with the JSON object only: {form}"""  # i18n: keep
MODE_WORDS = {
    "picture": '- "picture": the scene begins with the product\'s photo as its first frame - the product itself, as '
               "it is.",
    "continue": '- "continue": the scene goes on from the last frame of the scene before - one unbroken shot: the '
                "scene before leaves its subject in the frame. Not for the first scene.",
    # (64.4б; DirectorIssues: problem 267, recommendation Т49) a fox two scenes away from where its photo has it was
    # to end on that photo: it melted into it, as a slide does
    "frames": '- "frames": the scene goes from the last frame of the scene before to the product\'s photo as its last '
              "frame - a return to the product. Only while the subject is still where the photo has it: one that has "
              "walked, turned or been carried away cannot be back in a few seconds - end the film with another mode "
              "then. Not for the first scene.",
    "text": '- "text": by your words alone, nothing shown to the video model.',
}  # fmt: skip
# (52.6) asked only of a film whose video model films with sound
# (63.2и; DirectorIssues: problem 15, recommendation О) the sounds named are those a sound model makes well: it gave
# a low hum under 60 Hz for «wind», «a sip, a breath out» (53.7, measured) and a clear bark, clink and hiss
SOUND_RULE = ('- "sound": English, one short sentence: what is heard in the scene - the place\'s own sounds, the '
              "product's, what moves in it. No music and no speech unless the idea asks for them. The video model "
              "films the scene with this sound. Name sounds that have a shape of their own - a knock, steps, a "
              "splash, a hiss, a clink, a pour, a click, an engine - one or two that the picture shows being made. "
              'A steady air is no such sound: of "wind", "a breath", "silence", "ambience" a sound model makes a low '
              "hum - where a scene has only air, name what the air moves (leaves rustling, a flag flapping, rain "
              "on a roof).\n")  # fmt: skip
# (53.3) asked of a film with a narrator: the line read while the scene goes
SAY_CPS = 11  # characters a second a line may have: the voices read 12-14 (53.1) - a breath is left; (64.7;
# DirectorIssues, problem 216) at the voice's own pace: a narrator asked to read slower has shorter lines
SAY_BREATH_S = 0.5  # (64.11) ...and what a line takes besides its words: a breath between two phrases, its edges
SAY_RULE = ('- "say": the narrator\'s line read while the scene goes, in {tongue} - a voice-over that '
            "sells, not a description of the picture; at most {cps} characters for each second of the scene (a scene "
            'of 3 seconds - {three} characters); "" for a scene the narrator is silent in. The lines together are one '
            "short text that makes sense heard without the picture. Hours, prices, dates and phone numbers are the "
            "idea's own, none changed or left unsaid in part: {figures}\n")  # fmt: skip
# (64.7; DirectorIssues, problem 275) a director on this computer turned «9:00 - 21:45» into «from nine to nine
# forty-five»: a voice that reads figures right (audio_cpp.MODELS, `figures`) gets them as the idea has them
# (64.9, the live film; problem 276) ...and counts them as long as their figures are: «Чашка - 190 рублей» went to a
# scene of two seconds and was cut with the film
FIGURES = {True: "write them in figures, exactly as the idea does{count}.",
           False: "write them out in words, each number whole - 21:45 is said \"twenty-one forty-five\" in "
                  "{tongue}, never \"nine forty-five\"."}  # fmt: skip
COUNT = " - but count them as long as they are said: 190 is 13 characters, 21:30 is 25"
IDEAS = "the language of the idea"


def numbers_rule(in_figures: bool, tongue: str, reads: str) -> str:
    """(64.11) What the director is told of the numbers in the narrator's lines. `tongue` - the language as it is
    named to it, `reads` - its code: one written in signs has its numbers as short as its words."""
    return FIGURES[in_figures].format(tongue=tongue, count=COUNT if spoken.rate(reads) >= 1 else "")


def in_tongue(language: str) -> str:
    """(64.11) What the director is told of the language the narrator's lines are in: the one chosen for them - the
    idea may be written in another -, or the idea's."""
    called = tongues.called(language)
    return f"{called}, whatever language the idea is in" if called else IDEAS


# (64.11) the narrator's lines put into another language, of a film whose storyboard is written already
SAYS_SYSTEM = """You write the narrator's lines of a short product video. Its lines are written; the film is to be \
read in {tongue}. You get the film's idea and the lines, in the order they are read, each with about how many \
characters it has room for.

- Write each line anew in {tongue}, as a native speaker would say it aloud in an advert: the same meaning, natural \
words, not word for word. The lines together are one short text that makes sense heard without the picture.
- Each line is a whole phrase, as the one it stands for is - not a bare number or a heading: "8:00-21:30" alone is no \
line.
- Keep each line about as long as its room: say it shorter, keep what sells. Do not count the letters one by one - a \
few more are no harm.
- Names of brands and products stay as they are. Hours, prices, dates and phone numbers are the same, none changed or \
left out, a price in its own currency - roubles are roubles in any language: {figures}
- As many lines as you get, in their order.

Answer with the JSON object only: {form}"""  # i18n: keep


def says_question(idea: str, lines: list[tuple[str, int]], language: str,
                  figures: bool) -> tuple[str, str, str]:  # fmt: skip
    """(64.11) What the director is asked to put the narrator's `lines` - (line, how many characters it has room for) -
    into another language: (system, prompt, form). `language` '' - back into the idea's. `figures` - whether its numbers
    stay in figures."""
    tongue = tongues.called(language) or "the language the idea is written in"
    form = '{"lines": [' + ", ".join(['"..."'] * min(len(lines), 2)) + (", ..." if len(lines) > 2 else "") + "]}"
    listed = "\n".join(f"{n}. (about {most} characters) {line}" for n, (line, most) in enumerate(lines, start=1))
    prompt = (f"<idea>\n{idea}\n</idea>\n<lines>\n{listed}\n</lines>\n"
              f"Write the {len(lines)} lines in {tongue}. Answer with the JSON only.")  # fmt: skip
    numbers = FIGURES[figures].format(tongue=tongue, count="")  # as long as they are in the line before
    again = (f"{form} - {len(lines)} lines in {tongue}, every number the same, in {'figures' if figures else 'words'}, "
             "the other words as few as a line can do with: there is no time in the film for more")  # fmt: skip
    return SAYS_SYSTEM.format(tongue=tongue, figures=numbers, form=form), prompt, again


def says_room(lines: list[str], language: str, *, letters: float, figures: bool) -> list[int]:
    """(64.11) How many characters each of the `lines` has room for in `language`, for all of them to be read in
    `letters` characters of it: its numbers take what they are said in - «21:30» is 26 letters of French - and the rest
    is shared as the lines now share it. `figures` - they are written in figures: that much shorter than they are
    said. Never less than a short phrase: the film says itself what did not fit."""
    least = 14 * spoken.rate(language)
    numbers = [re.findall(r"\d[\d:., ]*\d|\d", line) for line in lines]

    def long(number: str) -> float:
        words = spoken.in_words(number, language)
        return len(words) if words != number else spoken.letters(number) * spoken.rate(language)

    said = [sum(map(long, own)) for own in numbers]
    words = [max(1, len(re.sub(r"\d", "", line))) for line in lines]
    room = max(0.0, letters - sum(said))
    return [round((sum(map(len, own)) if figures else takes) + max(least, room * share / sum(words)))
            for own, takes, share in zip(numbers, said, words, strict=True)]  # fmt: skip


def says_reader(lines: list[str], language: str, figures: bool = True, room: float = 0,
                kept: list[list[str]] | None = None) -> Callable[[str], dict[str, Any] | None]:  # fmt: skip
    """(64.11) What reads them: {lines} - as many as the `lines` asked to be put. None - asked again: no JSON, not so
    many lines, an empty one, they are in other letters than the language's, or a line has other figures than it had;
    the first time only - figures where words were asked for (`figures` false), (64.11б) and lines that are TOO_LONG
    for the film's `room`, as they are said: they wait in `kept`, and of the two answers the shorter is taken."""
    tries, kept = [0], [] if kept is None else kept

    def numbers(line: str) -> set[int]:
        return {int(n) for n in re.findall(r"\d+", line)} - {0, 1}  # «8:00» may be «8 Uhr», «a cup» - «1杯»

    def same(was: str, now: str) -> bool:
        one, other = numbers(was), numbers(now)
        if not one or not other or one == other:  # a number may be written in words in either
            return True
        return [int(n) for n in re.findall(r"\d", was)] == [int(n) for n in re.findall(r"\d", now)]  # «1 900» - «1,900»

    def long(found: list[str]) -> int:
        return sum(len(spoken.in_words(line, language)) for line in found)

    def taken(answer: str) -> list[str] | None:
        start, end = answer.find("{"), answer.rfind("}")
        try:
            data = json.loads(answer[start : end + 1]) if 0 <= start < end else None
        except json.JSONDecodeError:
            return None
        said = data.get("lines") if isinstance(data, dict) else None
        if not isinstance(said, list) or len(said) != len(lines):
            return None
        found = [" ".join(str(line).split())[: TEXT_CHARS["say"]] for line in said]
        if not all(found) or not tongues.may_be(" ".join(found), language):
            return None
        if not figures and tries[0] == 1 and any(map(numbers, found)):
            return None
        return found if all(same(was, now) for was, now in zip(lines, found, strict=True)) else None

    def read(answer: str) -> dict[str, Any] | None:
        tries[0] += 1
        found = taken(answer)
        if found and room and tries[0] == 1 and long(found) > room * TOO_LONG:
            kept.append(found)
            return None
        both = [*kept, *([found] if found else [])]
        return {"lines": min(both, key=long)} if both else None

    return read


# (53.4) asked of a film whose music is made
MUSIC_RULE = ('\nThe storyboard also names the film\'s music - "music": English, one sentence: the genre, the '
              "instruments, the mood, the tempo; no vocals.\n")  # fmt: skip
FORM = ('{{"scenes": [{{"mode": {modes}, "seconds": <number>, "words": "...", "prompt": "..."{sound}{say}}}, ...]'
        "{music}}} - {seconds} seconds in all")  # fmt: skip
# (63.1е; DirectorIssues, problem 6) asked of a film with a photo whose video model films «к фото»: a chain of scenes
# each going on from the one before greys and darkens - the photo brings the colours back
CHAIN = 2  # scenes in a row that go on from the one before
CHAIN_RULE = ('- Colours drift along a chain of "continue" scenes: each begins with the last frame of the one before, '
              'and the picture greys and darkens step by step. After {count} "continue" scenes in a row make the next '
              'scene "frames" - it ends on the product\'s photo, and the colours come back to it - or begin it with '
              'the photo ("picture").\n')  # fmt: skip
# (63.8, the live film: a fast model that films from a picture and not to one wrote three "continue" scenes in
# a row, and the fox grew redder with each) such a model has the one way back: a scene that begins with the photo
CHAIN_PHOTO = ('- Colours drift along a chain of "continue" scenes: each begins with the last frame of the one '
               'before, and the picture drifts from the product\'s colours step by step. After {count} "continue" '
               'scenes in a row begin the next scene with the product\'s photo ("picture"): the colours come back '
               'to it.\n')  # fmt: skip
MUSIC = ("", "made", "file")  # films.music: none, made by its description, the user's own file
MUSIC_FILES = (".wav", ".mp3", ".m4a", ".aac", ".flac", ".ogg", ".opus")
MUSIC_BYTES = 200 << 20
SAY_GAP_S = (0.15, 0.25)  # a line begins this long after its scene does, and this long after the line before ends
SAY_EARLY_S = 1.5  # (64.9) a line the film would cut begins before its scene - this long at most
SAY_CUT_S = 0.05  # the narrator going on past the film's end for longer loses a word
TOO_LONG = 1.2  # (64.11б) lines so many times longer, put into another language, than their film has room for
SAY_PAUSE_S = 0.25  # (64.11б) ...the pauses inside such a line: «En kop — 190» had half a second of silence in it
HURRY = (1.03, 1.06, 1.09, 1.12)  # (64.11) ...all the lines are read so much faster then: the least that is enough
SAY_OVER_S = 0.3  # (63.2г) a speaking scene's line this much longer than the scene is said: the lips stop before it
# (53.13) a scene's made sound that is not right is made again, by the next seed: so many takes at most. (64.2) With
# «Авто» the last of them is another model's, when one is here
FX_TAKES = 3
HUMS = 2  # (64.3) so many hums of one model - and it is not asked for this sound again
HEAR_USD = 0.2  # what the director's model's words on the sounds of one joining may cost
HEAR_TIMEOUT_S = 60.0  # one answer of it
SHAPES = ("wide", "tall", "square")
MODES = ("text", "picture", "continue", "frames")  # how a scene begins: film_scenes.mode
LEVEL_DB = (-12.0, 12.0)  # (63.2а) how far the film's music and its scenes' sounds may go from their usual level
TEMPO = (0.8, 1.25)  # (63.2в) the narrator's pace, of the voice's own: slower than this drags, faster gabbles
FILM_FIELDS = ("idea", "seconds", "shape", "photo", "director", "model_id", "status", "error", "file", "fade",
               "retakes", "after",
               "tokens", "cost_usd", "checks", "checking", "sound", "voice", "music", "music_words",
               "music_file",
               "music_db", "effects_db", "voice_tempo", "subtitles", "bed_words", "appearance",
               "voice_model", "music_model", "effects_model", "chosen", "fps", "voice_tone",
               "voice_language", "advice")  # fmt: skip
SOUNDS = ("voice", "music", "effects")  # (64.1) a film's parts of sound: each has a model of its own choice
SCENE_FIELDS = ("mode", "words", "prompt", "frames", "seed", "job_id", "status", "error", "cfg", "tries", "verdict",
                "reason", "sound_words", "say", "heard", "speaks", "lips", "before",
                "takes", "edited", "proposed",
                "say_take", "brief", "told_from", "says")  # fmt: skip
# («мелочи» С9) what of a scene's take before a new one is kept in its row (`before`, JSON) and given back
BEFORE = ("status", "job_id", "heard", "tries", "verdict", "reason")
UNLOOKED = {"cfg": None, "tries": 0, "verdict": "", "reason": ""}  # a scene the look has said nothing of (51.1)
TAKES = 4  # (63.1а) the takes a scene keeps, the one it has among them: the oldest of the others goes first
MARKS = (0.0, 10.0)  # the look's mark of a take


def heard_of(kept: str | None) -> dict[str, Any]:
    """What was heard in a scene's sounds (53.13; film_scenes.heard, JSON): {said: {file, heard - (64.10) of the
    narrator's line, when even its best reading is not clear}, own: {job, heard, bad, mark, replaced -
    the made one is in the film in its place} - the sound the video model filmed, made: {file, heard, bad, mark,
    takes} - the one the engine of sound made}; {} - nothing yet."""
    try:
        found = json.loads(kept) if kept else {}
    except json.JSONDecodeError:
        return {}
    return found if isinstance(found, dict) else {}


def music_key(words: str, seconds: float) -> tuple[Any, ...]:
    """What a film's made music is named by (`Director._piece`): its words, its length to a second - and the way
    it is made (63.8; DirectorIssues: problem 237): a piece made before it was asked longer and cut ends early,
    and is made anew the next time the film is joined."""
    return words, round(seconds), "cut"


def took(found: dict[str, Any], part: str) -> str:
    """(64.1) The model «Авто» has taken for a part of the film - video, voice, music, effects -; '' - none yet."""
    said = found["chosen"].get(part)
    return str(said.get("model") or "") if isinstance(said, dict) else ""


def sounds_by(found: dict[str, Any], part: str) -> str:
    """(64.1) The model a part of the film's sound is made by, as the film stands: the person's choice, else what
    «Авто» took, else the part's first - the one a film made before there was a choice sounds by."""
    return found[f"{part}_model"] or took(found, part) or audio_cpp.first_of(part)


def other_made(scene: dict[str, Any], named: str) -> bool:
    """(64.2) Whether a scene's made sound is the last take's, by another model than the one the person names now."""
    return bool(named) and (scene["heard"].get("made") or {}).get("by", named) != named


def needs(found: dict[str, Any]) -> tuple[str, ...]:
    """(64.2) The parts of a film as it stands that a model makes: its scenes, and of its sound what it has."""
    return ("video", *(part for part, has in (("voice", found["voice"]), ("music", found["music"] == "made"),
                                              ("effects", found["sound"] or found["bed_words"])) if has))  # fmt: skip


def tongue_of(found: dict[str, Any]) -> str:
    """(64.11) The language a film's narrator reads in; '' - not known."""
    return tongues.of_film(found["idea"], [s["say"] for s in found["scenes"]], found["voice_language"])


def says_of(found: dict[str, Any], scene: dict[str, Any]) -> dict[str, str]:
    """(64.11) A scene's line in every language the film has it in - {language: line}, '' - as the idea is: those kept
    (`says`), and the one it is read in now, by the name chosen for the film and by the language it is in."""
    has = scene["says"] | {found["voice_language"]: scene["say"], tongue_of(found): scene["say"]}
    ideas = tongues.one(found["idea"])
    return {"": has[ideas]} | has if ideas in has else has


def line_key(voice: str, text: str, take: int, tempo: float, model: str, tone: str = "",
             tongue: str = "") -> tuple[Any, ...]:  # fmt: skip
    """What a line's file is named by (`Director._piece`). "clip": read by the voice's clip (53.8) - a line read before
    that, by the model's own voices, is not kept. The first reading at the voice's own pace is named as it always was:
    a film joined before keeps its lines. (64.1) Another model than the part's first is named too, (64.7) and the
    tone, of a model that reads in it - in this language (64.11)."""
    first = ("clip", voice, text)
    reading = first if not take and tempo == 1.0 else (*first, take, tempo)
    tone = audio_cpp.tone_of(model, tone, tongue)
    return (*reading, *made_by("voice", model), *((f"tone:{tone}",) if tone else ()))


def in_figures(model: str, tongue: str) -> bool:
    """(64.11) Whether the director writes the numbers of a line in figures: they are put into words for the voice
    (`spoken.in_words`) - of a Russian line all but the years, so it has to read figures itself. Else it writes the
    words."""
    return tongue in numerals.KNOWN - {"ru"} or tongue in audio_cpp.MODELS.get(model, {}).get("figures", ())


def narrated(found: dict[str, Any], model: str) -> float:
    """(64.7) How fast the film's narrator reads, of the voice's own pace: the film's pace, and its tone's, if this
    model reads in it."""
    _name, longer = audio_cpp.TONES.get(audio_cpp.tone_of(model, found["voice_tone"], tongue_of(found)),
                                         ("", 1.0))  # fmt: skip
    return float(found.get("voice_tempo") or 1.0) / longer


def sound_key(scene: dict[str, Any], seconds: float, model: str) -> tuple[Any, ...]:
    """What a scene's made sound is named by (`Director._piece`). (The Studio's audit, Б1) Its number: two scenes
    of one length with the same words had one file between them, and the joining failed at the second."""
    return scene["n"], scene["sound_words"], round(seconds, 2), *made_by("effects", model)


def made_by(part: str, model: str) -> tuple[str, ...]:
    """(64.1) What the name of a piece has of the model that made it (`Director._piece`): nothing of the part's first -
    a film joined before keeps its pieces -, another's id."""
    return () if model == audio_cpp.first_of(part) else (model,)


def told_s(lines: list[str], tongue: str, pace: float) -> float:
    """(64.12) How many seconds the narrator's lines of a film take: their letters, the figures as they are said, at
    the voices' own speed in this language and the narrator's `pace`, and the gap after each."""
    read = [spoken.in_words(line, tongue) for line in lines if line]
    cps = audio_cpp.SPEECH_CPS * spoken.rate(tongue) * pace
    return sum(map(len, read)) / cps + SAY_GAP_S[1] * len(read)


def stretched(frames: list[int], seconds: float, fps: int, step: int,
              bounds: tuple[float, float] = SCENE_S) -> list[int]:  # fmt: skip
    """(64.12) Scenes of so many `frames` made to come to `seconds` together, as near as their frames go: each as many
    times longer or shorter as the others, none past a scene's own length - (64.8) `bounds`, this computer's: a Mac's
    chip films a scene of 2 s at most. Scenes too few or too many for it come as near as they can."""
    least, most = ((frames_for(s, fps, step) - 1) // step for s in bounds)
    have = [(n - 1) // step for n in frames]
    whole = min(most * len(have), max(least * len(have), round(seconds * fps / step)))
    want = [steps * whole / sum(have) for steps in have]
    made = [min(most, max(least, round(w))) for w in want]
    while (off := whole - sum(made)) != 0:
        go = 1 if off > 0 else -1
        able = [k for k, steps in enumerate(made) if (steps < most if off > 0 else steps > least)]
        made[max(able, key=lambda k: go * (want[k] - made[k]))] += go
    return [steps * step + 1 for steps in made]


def beginning(can: list[str], asked: str, first: bool) -> str:
    """How a scene begins: as it is asked, if the film's video model and its photo let it (`can`: `scene_modes`), else
    the nearest way they do; the `first` scene has nothing to go on from."""
    if asked in can and not (first and asked in ("continue", "frames")):
        return asked
    order = ("picture", "text") if first else ("continue", "picture", "text")
    return next(m for m in order if m in can)


def refitted(scene: dict[str, Any], found: dict[str, Any], photo: bool, was: dict[str, Any] | None,
             model: dict[str, Any]) -> dict[str, Any]:  # fmt: skip
    """(64.1) A scene of a film (`found`: as it stands) that another video model is to film now (`was` - the one
    before, None - it is not on this computer): as long as it was, in the new model's frames; beginning as that one
    can; its full description, written by the recipe of the model before, gone back to the storyboard's short one - it
    is written anew before the scene is filmed -, unless the person's own hand is in it. What the look said of its takes
    is of those takes."""
    rate, clip, can = found["fps"] or clip_of(was["clip"] if was else None)["fps"], model["clip"], scene_modes(
        model["modes"], photo)  # fmt: skip
    fields: dict[str, Any] = {"frames": frames_for((scene["frames"] - 1) / int(rate), int(clip["fps"]),
                                                   int(clip["step"]))}  # fmt: skip
    if can_film(model["modes"], photo):
        fields["mode"] = beginning(can, scene["mode"], scene["n"] == 1)
    if scene["brief"] and not scene["edited"] and (
            was is None or film_prompts.recipe(was) != film_prompts.recipe(model)):  # fmt: skip
        fields |= {"prompt": scene["brief"], "told_from": ""}
    return fields | UNLOOKED | {"proposed": ""}


def takes_of(kept: str | None, *, old: bool = False) -> list[dict[str, Any]]:
    """A scene's takes as its row keeps them (63.1а; film_scenes.takes, JSON), the oldest first: [{job, score - the
    look's mark, None: nobody looked -, verdict, reason, prompt and cfg - what it was filmed from -, from - the clip
    of the scene before it went on from, None: from none}]; [] - none. (64.7) Not those of the scene as it was before a
    change (`outdated`), unless `old`."""
    try:
        found = json.loads(kept) if kept else []
    except json.JSONDecodeError:
        return []
    found = [t for t in found if isinstance(t, dict) and t.get("job")] if isinstance(found, list) else []
    return found if old else [t for t in found if not t.get("old")]


def outdated(kept: str | None, own: str | None) -> str:
    """(64.7; DirectorIssues, problem 241) The takes a scene keeps, once the scene is changed: none of them is its take
    any more. They were forgotten at once, and their clips came out into the Studio's list as ordinary videos, one more
    set at each change. Now the spare ones are marked `old` - not shown anywhere - and go for good when the scene as it
    is now is filmed. The clip the scene has (`own`) is no spare: it stays, a video of the Studio's as it was."""
    spare = [t | {"old": True} for t in takes_of(kept, old=True) if t["job"] != own]
    return json.dumps(spare, ensure_ascii=False) if spare else ""


def _takes(conn: sqlite3.Connection, scenes: list[sqlite3.Row]) -> dict[int, list[dict[str, Any]]]:
    """Each scene's takes as the window is told them (63.1а) - {n: [take | {now - it is the scene's clip, clip - its
    file}]}: those whose clip is still a video of the Studio's (one deleted there is no take any more) and, of a
    scene that goes on from the one before, those that went on from the clip that scene has now - another take
    chosen there, and they began with a frame that is no more."""
    kept = {s["n"]: takes_of(s["takes"]) for s in scenes}
    jobs = sorted({t["job"] for takes in kept.values() for t in takes})
    marks = ", ".join("?" * len(jobs))
    found = f"SELECT id, file, seconds FROM visual_jobs WHERE status = 'done' AND id IN ({marks})"
    here = {row["id"]: row for row in conn.execute(found, jobs)} if jobs else {}
    shown, before = {}, None
    for scene in scenes:
        goes_on = scene["mode"] in ("continue", "frames")
        shown[scene["n"]] = [t | {"now": t["job"] == scene["job_id"], "clip": here[t["job"]]["file"] or "",
                                  "took": here[t["job"]]["seconds"]}
                             for t in kept[scene["n"]]
                             if t["job"] in here and (not goes_on or t.get("from") == before)]  # fmt: skip
        before = scene["job_id"]
    return shown


def _film(conn: sqlite3.Connection, row: sqlite3.Row) -> dict[str, Any]:
    """A film's row with its scenes in order, each with its clip (`clip`: the job's file, relative to data/media;
    '' - none yet) and how long that took to film (`took`, seconds): the window's cards and its «ещё ≈»."""
    scenes = conn.execute(
        "SELECT s.*, COALESCE(j.file, '') AS clip, j.seconds AS took FROM film_scenes s "
        "LEFT JOIN visual_jobs j ON j.id = s.job_id WHERE s.film_id = ? ORDER BY s.n", (row["id"],),
    ).fetchall()  # fmt: skip
    takes = _takes(conn, scenes)
    # (57.4) `lips`: {job, key} of the clip with its lips made - JSON as `heard` is
    listed = [{k: s[k] for k in s.keys() if k not in ("film_id", "before")} | {"heard": heard_of(s["heard"]),  # noqa: SIM118
              "speaks": bool(s["speaks"]), "lips": heard_of(s["lips"]), "takes": takes[s["n"]],
              "edited": bool(s["edited"]), "says": heard_of(s["says"])}
              for s in scenes]  # fmt: skip
    # (54.5) its joined video improved: the Studio's jobs, the newest first
    improved = [dict(j) | {"enhance": json.loads(j["enhance"])} for j in conn.execute(
        "SELECT id, status, error, file, width, height, fps, enhance FROM visual_jobs WHERE film_id = ? "
        "ORDER BY created_at DESC", (row["id"],)).fetchall()]  # fmt: skip
    return {**dict(row), "checks": bool(row["checks"]), "sound": bool(row["sound"]), "scenes": listed,
            "retakes": bool(row["retakes"]),  # (63.1г) the look films a bad take anew, or only marks it
            "after": heard_of(row["after"]),  # (63.1к) {size, motion}: improved so by itself once it is joined
            "chosen": heard_of(row["chosen"]),  # (64.1) {part: {model}}: what «Авто» took
            "advice": heard_of(row["advice"]),  # (64.12) {of, length, shape, ...}: what the director advised
            "improved": improved}  # fmt: skip


def film(conn: sqlite3.Connection, film_id: str) -> dict[str, Any] | None:
    """A film with its scenes in order, or None."""
    row = conn.execute("SELECT * FROM films WHERE id = ?", (film_id,)).fetchone()
    return _film(conn, row) if row else None


def films(conn: sqlite3.Connection, limit: int = 50) -> list[dict[str, Any]]:
    """The films, the newest first, each with its scenes."""
    rows = conn.execute("SELECT * FROM films ORDER BY created_at DESC, rowid DESC LIMIT ?", (limit,)).fetchall()
    return [_film(conn, row) for row in rows]


def new_film_id() -> str:
    return uuid.uuid4().hex[:12]


def new_film(conn: sqlite3.Connection, *, idea: str, seconds: int, shape: str = "wide", photo: str = "",
             director: str = "", model_id: str = "", checks: bool = True, sound: bool = True, voice: str = "",
             music: str = "", music_words: str = "", voice_model: str = "", music_model: str = "",
             effects_model: str = "", film_id: str | None = None) -> dict[str, Any]:  # fmt: skip
    """A film begun: a draft, no scenes yet. `checks` (51.1) - its scenes are looked at once filmed; `sound` (52.6)
    - they are filmed with sound, when the video model films it; `voice` (53.3) - the narrator's, '' - none;
    `music` (53.4) - '' none, 'made' by `music_words`; `model_id` and the sounds' models (64.1) - the person's
    choice, '' - «Авто». `film_id`: chosen beforehand - its photo is kept under it."""
    film_id = film_id or new_film_id()
    conn.execute(
        "INSERT INTO films (id, idea, seconds, shape, photo, director, model_id, checks, sound, voice, music, "
        "music_words, voice_model, music_model, effects_model) VALUES "
        "(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (film_id, idea, seconds, shape, photo, director, model_id, int(checks), int(sound), voice, music, music_words,
         voice_model, music_model, effects_model),
    )  # fmt: skip
    return film(conn, film_id)


def update_film(conn: sqlite3.Connection, film_id: str, **fields: Any) -> None:
    unknown = set(fields) - set(FILM_FIELDS)
    if unknown:
        raise ValueError(f"not a film's field: {sorted(unknown)}")
    names = ", ".join(f"{k} = ?" for k in (*fields, "updated_at"))
    conn.execute(f"UPDATE films SET {names} WHERE id = ?", (*fields.values(), utc_now(), film_id))


def set_scenes(conn: sqlite3.Connection, film_id: str, scenes: list[dict[str, Any]]) -> None:
    """The storyboard written (or written anew): these scenes, numbered from 1, in place of the ones before - none
    of them filmed yet."""
    conn.execute("DELETE FROM film_scenes WHERE film_id = ?", (film_id,))
    conn.executemany(
        "INSERT INTO film_scenes (film_id, n, mode, words, prompt, frames, seed, sound_words, say, brief) VALUES (?, "
        "?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [(film_id, n, s["mode"], s.get("words", ""), s["prompt"], int(s["frames"]), s.get("seed"),
          s.get("sound_words", ""), s.get("say", ""), s.get("brief", "")) for n, s in enumerate(scenes, start=1)],
    )  # fmt: skip
    conn.execute("UPDATE films SET updated_at = ? WHERE id = ?", (utc_now(), film_id))


def update_scene(conn: sqlite3.Connection, film_id: str, n: int, **fields: Any) -> None:
    unknown = set(fields) - set(SCENE_FIELDS)
    if unknown:
        raise ValueError(f"not a scene's field: {sorted(unknown)}")
    names = ", ".join(f"{k} = ?" for k in fields)
    conn.execute(f"UPDATE film_scenes SET {names} WHERE film_id = ? AND n = ?", (*fields.values(), film_id, n))
    conn.execute("UPDATE films SET updated_at = ? WHERE id = ?", (utc_now(), film_id))


def improved(conn: sqlite3.Connection, film_id: str) -> tuple[tuple[str, ...], set[str]]:
    """The film's improved videos («Улучшить…», 54.5), as a new join must leave them (the Studio's audit, А3): how
    their files' names begin - `film-<film>-<job>`, the video and its poster - and, of those that wait or go on, the
    names of the joined videos they are made from."""
    starts, sources = [], set()
    rows = conn.execute("SELECT id, status, enhance FROM visual_jobs WHERE film_id = ?", (film_id,)).fetchall()
    for job_id, status, how in rows:
        starts.append(f"film-{film_id}-{job_id}")
        if status in visual.LIVE and how:
            sources.add(str(json.loads(how).get("source") or ""))
    return tuple(starts), sources


def delete_film(conn: sqlite3.Connection, film_id: str) -> None:
    """The film and its scenes gone; its files stay until the cleanup of old pictures comes to them."""
    conn.execute("DELETE FROM films WHERE id = ?", (film_id,))


class DirectorError(Exception):
    """A film that cannot be made as asked; the message is for the window."""

    def __init__(self, message: str, status: int = 409):
        super().__init__(message)
        self.status = status


def _within(text: Any, limit: int) -> str:
    """A scene's text written by hand, its spaces made single. («Мелочи» С6) One longer than the hub keeps is refused
    in words: it was cut to `limit` without a word - the request took more - and the person's line lost its end."""
    said = " ".join(str(text).split())
    if len(said) > limit:
        raise DirectorError(tr("слишком длинно: не больше {count} знаков", count=limit), 422)
    return said


def role_model(conn: sqlite3.Connection) -> str | None:
    """The model of the role «Режиссёр», if one is chosen."""
    roles = model_settings.current(conn, model_settings.ALL)[1].get("roles") or {}
    return roles.get(ROLE) or None


def question(idea: str, seconds: int, shape: str, modes: list[str], photo: bool, *, sound: bool = False,
             say: bool = False, music: bool = False, appearance: bool = False, pace: float = 1.0,
             figures: bool = False, tongue: str = "", limits: Limits = USUAL) -> tuple[str, str, str]:  # fmt: skip
    """What the director is asked: (system, prompt, form) - the form is said again when the answer is not it.
    `sound` (52.6) - the film is filmed with sound: what is heard in each scene is asked too; `say` (53.3) - the
    film has a narrator: each scene's line, (64.7) as long as fits at the narrator's `pace`, its numbers in `figures`
    for a voice that reads them, (64.11) in the language `tongue` - '' the idea's; `music` (53.4) - its music is made:
    what music; `appearance` (64.0) - its scenes are described one by one later: how the whole film looks; `limits`
    (64.8) - how many scenes and how long this computer films."""
    can = scene_modes(modes, photo)
    form = FORM.format(modes=" | ".join(f'"{m}"' for m in can), seconds=seconds,
                       sound=', "sound": "..."' if sound else "", say=', "say": "..."' if say else "",
                       music=(', "music": "..."' if music else "")
                       + (', "appearance": "..."' if appearance else ""))  # fmt: skip
    cps = int(SAY_CPS * pace)
    numbers = numbers_rule(figures, tongues.called(tongue) or IDEAS, tongues.one(idea, tongue))
    chain = ""  # (63.1е) only of a film that can come back to the photo: by a scene that ends on it, or begins with it
    if "continue" in can and ("frames" in can or "picture" in can):
        chain = (CHAIN_RULE if "frames" in can else CHAIN_PHOTO).format(count=CHAIN)
    most = "" if limits == USUAL else f" At most {limits.scenes[1]} scenes."
    low, high = limits.scene_s
    system = SYSTEM.format(modes="\n".join(MODE_WORDS[m] for m in can), low=low, high=high, most=most, form=form,
                           chain=chain, writing=film_prompts.NO_WRITING,
                           told=" Prices, hours and names are the narrator's to say." if say else "",
                           sound=SOUND_RULE if sound else "",
                           say=SAY_RULE.format(cps=cps, three=3 * cps, tongue=in_tongue(tongue), figures=numbers)
                           if say else "",
                           music=(MUSIC_RULE if music else "")
                           + (film_prompts.APPEARANCE_RULE if appearance else ""))  # fmt: skip
    frame = {"wide": "wide (landscape)", "tall": "tall (portrait, for a phone)", "square": "square"}[shape]
    prompt = (f"<idea>\n{idea}\n</idea>\nThe film: {seconds} seconds, {frame}. "
              + ("The product's photo is attached." if photo else "There is no photo of the product.")
              + " Write the storyboard" + languages_of(idea, tongue if say else "")
              + ". Answer with the JSON only.")  # fmt: skip
    return system, prompt, form


def languages_of(idea: str, tongue: str) -> str:
    """(64.12) The languages of a storyboard named once more, where it is asked for: the director on this computer read
    the rules and wrote a Danish film's lines in the idea's Russian, and a Russian film's cards in English (the stand,
    2026-12-14). '' - neither is known."""
    seen, read = tongues.called(tongues.one(idea)), tongues.called(tongue)
    named = [f'every "words" in {seen}'] if seen else []
    named += [f'every "say" in {read}'] if read else []
    return ": " + ", ".join([*named, 'every "prompt" in English']) if named else ""


def unsaid(idea: str, lines: list[str], tongue: str) -> list[str]:
    """(64.12 live; DirectorIssues, problem 296) The hours, prices, dates and phones of the idea that the narrator's
    lines leave out: a number of two digits or more, looked for in figures - 9:00 may be «9 Uhr», 19:30 «7:30» - and in
    the words of the narrator's language."""
    text = " ".join(lines)
    figures = {int(n) for n in re.findall(r"\d+", text)}
    whole = {re.sub(r"\D", "", n) for n in film_advice.NUMBER.findall(text)}

    def said(number: str) -> bool:
        if spoken.in_words(number, tongue).lower() in text.lower() or re.sub(r"\D", "", number) in whole:
            return True
        hour = re.fullmatch(r"(\d{1,2})[:.](\d\d)", number)
        return bool(hour) and {int(hour[1]), int(hour[1]) % 12} & figures != set() and (
            not int(hour[2]) or int(hour[2]) in figures)  # fmt: skip

    return [n for n in dict.fromkeys(film_advice.NUMBER.findall(idea))
            if len(re.sub(r"\D", "", n)) > 1 and not said(n)]  # fmt: skip


def reader(*, clip: dict[str, Any], modes: list[str], photo: bool, seconds: int, sound: bool = False,
           say: bool = False, music: bool = False, appearance: bool = False, idea: str = "", tongue: str = "",
           lost: Callable[[list[str]], list[str]] | None = None,
           told: Callable[[list[str]], float] | None = None,
           limits: Limits = USUAL) -> Callable[[str], dict | None]:  # fmt: skip
    """What reads the director's answer: {scenes: [{mode, words, prompt, frames, sound_words - what is heard, of a
    film with sound (52.6), else '', say - the narrator's line, of a film with one (53.3), else ''}], music_words -
    of a film whose music is made (53.4), appearance - of one whose scenes are described one by one (64.0), else '',
    notes} - a scene's seconds into
    the frames the family's VAE takes (`clip`: fps, step), its length within a scene's, a mode this film cannot
    film put right; None - no storyboard, asked again: no JSON, no scenes or too many, a scene with no prompt, and -
    the first time only - a length far from the one asked. (64.12) The scenes are brought to that length (`stretched`):
    24 seconds asked are 24, not some 20 to 28; only the narrator's lines may keep the film longer, as long as they are
    read (`told` - how long that is). What it comes to otherwise is said. The languages are checked too: `idea` - the
    code of the one the person wrote in, its cards are in it, `tongue` - the one chosen for the narrator, '' - none. In
    others, the first answer is asked again, and of the second `foreign` says that its lines are not in that one yet.
    `lost` (`unsaid`) - the idea's numbers its lines leave out: asked again once, then said. What an answer asked again
    was wrong in is `read.why`, for the director (judge.complete). `limits` (64.8) - as `question` has them: a scene
    is stretched within this computer's scene lengths too."""
    can, fps, step, tries = scene_modes(modes, photo), int(clip["fps"]), int(clip["step"]), [0]

    def read(answer: str) -> dict[str, Any] | None:
        tries[0] += 1
        start, end = answer.find("{"), answer.rfind("}")
        try:
            data = json.loads(answer[start : end + 1]) if 0 <= start < end else None
        except json.JSONDecodeError:
            data = None
        listed = data.get("scenes") if isinstance(data, dict) else None
        if not isinstance(listed, list) or not limits.scenes[0] <= len(listed) <= limits.scenes[1]:
            return None
        scenes = []
        for item in listed:
            prompt = " ".join(str(item.get("prompt") or "").split()) if isinstance(item, dict) else ""
            if not prompt:
                return None
            try:
                length = float(item.get("seconds") or 0) or float(item.get("frames") or 0) / fps
            except TypeError, ValueError:
                return None
            length = min(limits.scene_s[1], max(limits.scene_s[0], length or limits.scene_s[1]))
            words = " ".join(str(item.get("words") or "").split()) or prompt
            heard = " ".join(str(item.get("sound") or "").split())[: visual.SOUND_WORDS] if sound else ""
            line = " ".join(str(item.get("say") or "").split())[: TEXT_CHARS["say"]] if say else ""
            scenes.append({"mode": beginning(can, str(item.get("mode") or ""), not scenes),
                           "words": words[: TEXT_CHARS["words"]], "prompt": prompt[: TEXT_CHARS["prompt"]],
                           "brief": prompt[: TEXT_CHARS["prompt"]],
                           "frames": frames_for(length, fps, step), "sound_words": heard, "say": line})  # fmt: skip
        got = sum(s["frames"] - 1 for s in scenes) / fps
        notes = []
        # none chosen: the idea itself may ask for another («ролик на немецком»), and the lines tell it (`tongue_of`)
        foreign = bool(say and tongue) and tongues.is_other(" ".join(s["say"] for s in scenes), tongue, idea)
        # a scene without its card has its prompt there: English, whatever the person reads
        unseen = any(tongues.is_other(s["words"], idea) for s in scenes)
        left = lost([s["say"] for s in scenes]) if lost is not None and say else []
        wrong = [f"The scenes come to {got:g} seconds, not {seconds}."] if abs(got - seconds) > seconds * NEAR else []
        wrong += [f'Every "say" has to be in {tongues.called(tongue)}.'] if foreign else []
        wrong += [f'Every "words" has to be in {tongues.called(idea)}.'] if unseen else []
        wrong += [f"The narrator leaves out {', '.join(left)}: a price, an hour, a date or a phone number of the idea "
                  'has to be heard in a "say".'] if left else []  # fmt: skip
        if tries[0] == 1 and wrong:
            read.why = " ".join(wrong)
            return None
        lines = told([s["say"] for s in scenes]) if told is not None and say else 0.0
        asked = max(seconds, min(got, lines))  # never longer than the director wrote it
        for scene, frames in zip(
            scenes, stretched([s["frames"] for s in scenes], asked, fps, step, limits.scene_s), strict=True
        ):
            scene["frames"] = frames
        got = sum(s["frames"] - 1 for s in scenes) / fps
        if round(got) != seconds:
            notes.append(tr("сценарий вышел на {got} с вместо {asked} с", got=round(got), asked=seconds))
        if left:
            notes.append(tr("диктор не называет: {numbers} — впишите в реплику сцены, если это важно",
                            numbers=", ".join(left)))  # fmt: skip
        tune = " ".join(str(data.get("music") or "").split())[: visual.SOUND_WORDS] if music else ""
        looks = film_prompts.fitted(str(data.get("appearance") or ""), TEXT_CHARS["appearance"]) if appearance else ""
        return {"scenes": scenes, "notes": notes, "music_words": tune, "appearance": looks, "foreign": foreign}

    return read


# (63.1д) a scene written anew by the person's wish, said in their own language
WISH_CHARS = 600
REWRITE_SYSTEM = """You are the director of a short product video. One scene of its storyboard is to be changed as \
the user asks. You get the film's idea, the scene - what happens in it, how it begins, how long it is, the prompt a \
video model films it from - and the user's wish, in the user's own language.

Write the scene anew so that it does what the user asks and is the same scene otherwise:
- "prompt": {anew} Name the parts that must keep their number, shape and place, and say that they keep them. Invent \
no text, logos or labels on the product.
- {retell}Something must visibly move; do not write "static" or "still" in a scene whose subject moves.
- "words": one short sentence saying what happens in the scene now, in the language of the idea - the user reads it.

Answer with the JSON object only: {form}"""  # i18n: keep
REWRITE_ANEW = ("English, one paragraph. Begin with the motion: who or what moves and how, concretely, in the present "
                "tense. Then the camera, the light, the style - briefly. One action only.")  # fmt: skip
REWRITE_RETELL = ("A scene that begins with a picture: the video model sees that frame already - do not retell what it "
                  "shows, say what happens next. ")  # fmt: skip
REWRITE_FORM = '{{"words": "...", "prompt": "...{length}"}}'


def rewrite_question(idea: str, scene: dict[str, Any], seconds: float, wish: str,
                     room: film_prompts.Words | None = None) -> tuple[str, str, str]:  # fmt: skip
    """What the director is asked to write one scene anew (63.1д): (system, prompt, form). `room` (64.0) - the words
    of a scene's full prompt, for a scene that has one; None - the short rule."""
    prompt = (f"<idea>\n{idea}\n</idea>\n<scene>\nWhat happens: {scene['words']}\nIt begins {BEGINS[scene['mode']]}.\n"
              f"It is {seconds:g} seconds long.\nThe prompt it is filmed from: {scene['prompt']}\n</scene>\n"
              f"<wish>\n{wish}\n</wish>\nWrite the scene anew. Answer with the JSON only.")  # fmt: skip
    form = REWRITE_FORM.format(length=film_prompts.length(room))
    system = REWRITE_SYSTEM.format(anew=film_prompts.anew(room) or REWRITE_ANEW, form=form,
                                   retell="" if room else REWRITE_RETELL)  # fmt: skip
    return system, prompt, form


def rewrite_reader(scene: dict[str, Any]) -> Callable[[str], dict[str, Any] | None]:
    """What reads a scene written anew (63.1д): {prompt, words} - the words the scene had, when the model gave
    none; None - no scene, asked again: no JSON, no prompt."""

    def read(answer: str) -> dict[str, Any] | None:
        start, end = answer.find("{"), answer.rfind("}")
        try:
            data = json.loads(answer[start : end + 1]) if 0 <= start < end else None
        except json.JSONDecodeError:
            data = None
        prompt = " ".join(str(data.get("prompt") or "").split()) if isinstance(data, dict) else ""
        if not prompt:
            return None
        words = " ".join(str(data.get("words") or "").split()) or scene["words"]
        return {"prompt": prompt[: TEXT_CHARS["prompt"]], "words": words[: TEXT_CHARS["words"]]}

    return read


LOOK_FRAMES = 6  # of a scene shown to the look, evenly from its first to its last: what changes between them
LOOK_SIDE = 768  # their longer side, points: a scene's own size or near it - small parts are told one from another
LOOK_TIMEOUT_S = 120.0  # one answer of the look's
# (М4, the live check of 2026-12-07: qwen27b on this computer wrote 5709 pieces of reasoning over one scene and did not
# answer in LOOK_TIMEOUT_S) a director on this computer thinks less, and its answer is cut at this length - llama.cpp
# counts the reasoning in it; a cloud one is asked as the judge asks
LOOK_EFFORT = "low"
LOOK_TOKENS = 4096
LOOK_MISSES = 2  # scenes in a row the look said nothing of in time or in the form asked: the rest are not looked at
RETAKES = 2  # times the look has one scene filmed anew
LOOK_USD = 0.5  # what the looks of one shooting may cost
CFG_ROOM = 2.0  # how far from the video model's own guidance the look may go
# why a take does not stay, and what the scene's card says when the model gave no words of its own
REASONS = {"product": N_("товар не тот, что на фото"), "motion": N_("движение не то, что в описании"),
           "geometry": N_("детали меняют число, форму или место"), "artifacts": N_("в кадре искажения"),
           "colours": N_("цвет ушёл от исходного"), "scene": N_("снято не то, что в описании")}  # fmt: skip
LOOK_SYSTEM = """You are the director of a short product video. A video model has just filmed one scene from your \
prompt; you check the take. You get the scene - what happens in it, how it begins, the prompt it was filmed from - \
and pictures: {frames} frames of the take in order, evenly spread from its first to its last{photo}.

Look at the frames one after another, as a viewer sees them. First find the parts of the subject that must stay \
what they are - name them and count them in the first frame. What they look like is what that frame shows, not what \
the prompt calls them: a mark the prompt calls a dot and that frame shows with a tail is right with its tail. Then go \
frame by frame: are they all there, as many, of the same shape, in their places relative to each other? Does what \
moves go the way the scene asks? Does what the scene does not move stay as it began?

Reject the take for a fault a viewer sees at once:
- "product": {product}; text or a logo made up on it.
- "motion": nothing happens - the frames are one picture, though the scene is of something moving; or what moves \
is not what the scene asks for, or it goes the other way.
- "geometry": the subject does not keep its build - a part appears, vanishes, doubles or changes its number; parts \
drift from their places, lose their even spacing or their shape; the subject's outline or proportions change where \
the scene asks for no such change. What the camera's own move, the one the scene asks for, takes out of the frame is \
no fault; nor is a part that goes under a highlight, a lid or a hand and comes out again.
- "artifacts": broken shapes - melted or smeared things, extra limbs or fingers, a garbled face; a frame that is \
blank or noise.
- "colours": the colours or the light drift from where the take began - it greys, darkens or burns out.
- "scene": the take shows something other than the scene asked for - an action the prompt does not have, or one \
it has is missing{next}.
Grain, a slight flicker, a soft frame stay: a take filmed anew costs minutes. But a fault is not accepted because \
the rest of the take is good.

Mark every take - "score", 0 to 10: how good it is for a viewer as a whole. 10 - nothing to mend; 5 - a fault that \
spoils it; 0 - not to be shown. Of a scene's takes the one with the highest mark is kept, so mark a take you reject \
by how near it is to a good one.

When you reject, write the prompt anew so that the fault does not come back: {anew} If the prompt asked for two \
actions, keep the one the scene is about. Name the parts that must keep their number, shape and place, and say that \
they keep them - once, in a few words. Write only what is to be seen, never what is not: "no zoom" is filmed as a \
zoom, "no mark appears" as marks appearing. {retell}Do not write "static" or "still" in a scene whose subject \
moves.{again}{cfg}

Answer with the JSON object only: {form}"""  # i18n: keep
LOOK_ANEW = ("English, one paragraph, the same scene. Begin with the motion - who or what moves and how. One action "
             "only.")  # fmt: skip
LOOK_RETELL = "Do not retell what the first frame shows. "
# (64.4б; DirectorIssues, problem 1) a part that broke once broke again by a longer prompt about the same motion: the
# second time the scene asks for less
LOOK_AGAIN = (" The scene was filmed before, and that take was rejected: {reason} If the same fault is in this take "
              "too, more words about it will not mend it: ask for less. Let the part that broke rest where it is, as "
              "the first frame has it, and let the camera or the light do the moving.")  # fmt: skip
LOOK_NEXT = ("; or the subject has left the frame by the last picture - the next scene goes on from that very frame, "
             "and needs it there")  # fmt: skip
LOOK_PHOTO = ", then the product's photo - the last picture"
LOOK_PRODUCT = {True: "the product is not the one in the photo - another shape or colour, another thing",
                False: "the product turns into another thing during the take - another shape or colour"}  # fmt: skip
LOOK_CFG = (' You may also set "cfg", the video model\'s guidance, {low:g} to {high:g} (it was {now:g}): higher '
            "keeps closer to the prompt, lower moves more freely.")  # fmt: skip
LOOK_FORM = ('{{"seen": "<what changes from frame to frame: the parts, their number and places - two sentences at '
             'most>", "ok": true, "score": <0 to 10>}} - or {{"seen": "...", "ok": false, "score": <0 to 10>, '
             '"why": {whys}, "reason": "<one short sentence, in {tongue}>", '
             '"prompt": "<the prompt written anew{length}>"{cfg}}}')  # fmt: skip
# (64.9, the live film) the look was told by the scene's own words that the marks are three, and said «three» of a last
# frame with two of them: it named the loss in one look of twelve. Shown the first and the last frame alone, and not
# told of the scene, the same model found the loss every time, and none in the good takes: it counts first, and the
# look is told of it
COUNT_SYSTEM = """You look at pictures closely and say exactly what is drawn in them, not what you would expect.

The first picture is how a video take begins, the second is how it ends. Things may have moved, turned or come nearer \
between them. Find the small parts that belong to the build of the main thing there - marks, spots, buttons, wheels, \
fingers, petals, letters - and count each kind in the first picture, then in the second one anew. A part hidden behind \
something, or outside the second picture because it shows the thing from nearer, is not missing. Steam, smoke, liquid, \
light and shadow are no parts.

Answer with the JSON object only: {form}"""  # i18n: keep
COUNT_FORM = ('{"first": "<the parts and how many of each>", "last": "<the same parts: how many, and where>", '
              '"changed": "<which part is missing or added in the second picture; empty - none>"}')  # fmt: skip
COUNT_CHARS = 300
LOOK_COUNTED = (
    "Somebody who was shown only the take's first and last frames, and not told of the scene, counted the "
    "parts: first - {first}; last - {last}; changed - {changed}. Look at the last frame again: a part that "
    'is gone or added there, with nothing in the scene that explains it, is a "geometry" fault.\n'
)
BEGINS = {"picture": "with the product's photo as its first frame",
          "continue": "with the last frame of the scene before - one unbroken shot",
          "frames": "with the last frame of the scene before, and ends on the product's photo",
          "text": "by the prompt alone"}  # fmt: skip


def cfg_room(model: dict[str, Any], scene: dict[str, Any]) -> tuple[float, float, float] | None:
    """The guidance the look may ask for: (the lowest, the highest, the scene's now) - or None: a model installed
    with none (cfg 1, the distilled ones) films worse with any, and twice as long."""
    own = float(model.get("cfg") or 1.0)
    if own <= 1.0:
        return None
    return max(1.5, own - CFG_ROOM), own + CFG_ROOM, float(scene.get("cfg") or own)


def look_question(scene: dict[str, Any], *, photo: bool, cfg: tuple[float, float, float] | None,
                  frames: int = LOOK_FRAMES, room: film_prompts.Words | None = None, goes_on: bool = False,
                  counted: dict[str, str] | None = None) -> tuple[str, str, str]:  # fmt: skip
    """What the look at a filmed scene asks (51.2): (system, prompt, form). `cfg` - `cfg_room`'s; `room` (64.0) - the
    words of a full prompt, when the video model wants one: the prompt written anew is as full. (64.4б) `goes_on` - the
    next scene begins with this take's last frame. A scene rejected before says for what. `counted` (64.9) - what
    `count_reader` read, when the parts did not add up."""
    # (63.8, the live film) told «in the language of what happens in the scene», a model on this computer gave
    # the reason of three rejected takes of four in English: the window's language is named to it, as the
    # listener's is (hearing.TONGUES, 53.16)
    form = LOOK_FORM.format(whys=" | ".join(f'"{why}"' for why in REASONS), cfg=', "cfg": <number>' if cfg else "",
                            tongue=hearing.TONGUES.get(language(), "English"),
                            length=film_prompts.length(room))  # fmt: skip
    said = LOOK_CFG.format(low=cfg[0], high=cfg[1], now=cfg[2]) if cfg else ""
    before = scene.get("reason") if scene.get("tries") and scene.get("verdict") == "reject" else ""
    before = before and before.rstrip(" .!") + "."
    system = LOOK_SYSTEM.format(frames=frames, photo=LOOK_PHOTO if photo else "", product=LOOK_PRODUCT[photo],
                                cfg=said, form=form, anew=film_prompts.anew(room) or LOOK_ANEW,
                                retell="" if room else LOOK_RETELL, next=LOOK_NEXT if goes_on else "",
                                again=LOOK_AGAIN.format(reason=before) if before else "")  # fmt: skip
    prompt = (f"<scene>\nWhat happens: {scene['words']}\nIt begins {BEGINS[scene['mode']]}.\n"
              f"The prompt it was filmed from: {scene['prompt']}\n</scene>\n"
              + (LOOK_COUNTED.format(**counted) if counted else "")
              + f"The pictures: the take's {frames} frames in order" + (", then the product's photo" if photo else "")
              + ". Does the take stay? Answer with the JSON only.")  # fmt: skip
    return system, prompt, form


def count_question() -> tuple[str, str, str]:
    """(64.9) What is asked of a take's first and last frames before the look at it: (system, prompt, form)."""
    return (COUNT_SYSTEM.format(form=COUNT_FORM),
            "The take's first frame, then its last. Count, and answer with the JSON only.", COUNT_FORM)  # fmt: skip


def count_reader(answer: str) -> dict[str, str] | None:
    """What reads the count: {first, last, changed} - `changed` '': the parts are as many; None - no count, asked
    again."""
    start, end = answer.find("{"), answer.rfind("}")
    try:
        data = json.loads(answer[start : end + 1]) if 0 <= start < end else None
    except json.JSONDecodeError:
        data = None
    if not isinstance(data, dict) or not all(isinstance(data.get(key), str) for key in ("first", "last", "changed")):
        return None
    said = {key: " ".join(data[key].split())[:COUNT_CHARS] for key in ("first", "last", "changed")}
    if said["changed"].strip(" .").lower() in ("none", "empty", "nothing", "no"):
        said["changed"] = ""
    return said


def look_reader(cfg: tuple[float, float, float] | None) -> Callable[[str], dict[str, Any] | None]:
    """What reads the look's answer (51.2): {ok, why, reason, prompt, cfg, score} - `prompt` '' and `cfg` None: as
    they were; a guidance outside `cfg`'s room is brought into it, one for a model that takes none is dropped. (63.1а)
    `score` - the take's mark, within MARKS; None - the model gave none: a take that stays is no worse for it, and of
    the rejected ones such a take is the worst. None - not a verdict, asked again: no JSON, no `ok` that is true or
    false. What the model saw (`seen`: it is asked to say it before the verdict, so that it looks) is not kept."""

    def read(answer: str) -> dict[str, Any] | None:
        start, end = answer.find("{"), answer.rfind("}")
        try:
            data = json.loads(answer[start : end + 1]) if 0 <= start < end else None
        except json.JSONDecodeError:
            data = None
        if not isinstance(data, dict) or not isinstance(data.get("ok"), bool):
            return None
        score = None
        if not isinstance(data.get("score"), bool):  # true is no mark, though Python counts it as 1
            with contextlib.suppress(TypeError, ValueError):
                given = float(data.get("score"))
                if given == given:  # NaN is no mark either
                    score = round(min(MARKS[1], max(MARKS[0], given)), 1)
        if data["ok"]:
            return {"ok": True, "why": "", "reason": "", "prompt": "", "cfg": None, "score": score}
        why = data.get("why") if data.get("why") in REASONS else "scene"
        reason = " ".join(str(data.get("reason") or "").split())[: TEXT_CHARS["words"]]
        if not reason or not hearing.in_tongue(reason):
            reason = tr(REASONS[why])
        prompt = " ".join(str(data.get("prompt") or "").split())[: TEXT_CHARS["prompt"]]
        asked = None
        if cfg is not None:
            with contextlib.suppress(TypeError, ValueError):
                asked = round(min(cfg[1], max(cfg[0], float(data.get("cfg")))), 2)
        return {"ok": False, "why": why, "reason": reason, "prompt": prompt, "cfg": asked, "score": score}

    return read


def unlooked(missed: list[int], why: str) -> str:
    """(М4) The film's words of the scenes its look said nothing of while the others were looked at - '' none - and
    why, as of the last of them."""
    if not missed:
        return ""
    if len(missed) == 1:
        return tr("сцена {n} не проверена: {error}", n=missed[0], error=why)
    return tr("сцены {scenes} не проверены: {error}", scenes=", ".join(map(str, missed)), error=why)


DESCRIBE_TIMEOUT_S = 120.0  # one answer with a scene's full prompt
DESCRIBE_MISSES = 2  # descriptions in a row that did not come out: the rest are not asked for


def undescribed(tells: dict[str, Any]) -> str:
    """(64.0) The film's words of the scenes whose full description did not come out - '' none - and why, as of the
    last of them."""
    if not tells["missed"]:
        return ""
    if len(tells["missed"]) == 1:
        return tr("сцена {n} описана коротко: {error}", n=tells["missed"][0], error=tells["why"])
    return tr("сцены {scenes} описаны коротко: {error}", scenes=", ".join(map(str, tells["missed"])),
              error=tells["why"])  # fmt: skip


def laid(starts: list[float], longs: list[float], seconds: float, fixed: set[int] | None = None,
         early: float = SAY_EARLY_S) -> tuple[list[float], float]:  # fmt: skip
    """When each of the narrator's lines begins in a film of `seconds`, and how far the last goes past its end: each
    with its scene (`starts`), or once the line before has ended. (64.9, the live film) The last line began with its
    scene and was cut with the film, while there was silence between the ones before it: lines that do not fit are
    said earlier now, `early` seconds before their scenes at most - but not those of `fixed`, a mouth in the frame
    moves to them."""
    begins: list[float] = []
    for k, at in enumerate(starts):
        begins.append(max(at + SAY_GAP_S[0], begins[-1] + longs[k - 1] + SAY_GAP_S[1] if begins else 0.0))
    end = seconds
    for k in range(len(starts) - 1, -1, -1):
        late = begins[k] + longs[k] - end
        if late <= 0 or k in (fixed or ()):
            break
        begins[k] -= min(late, max(0.0, begins[k] - max(starts[k] - early, SAY_GAP_S[0])))
        end = begins[k] - SAY_GAP_S[1]
    for k in range(1, len(starts)):  # one that could not give way: the next goes after it all the same
        begins[k] = max(begins[k], begins[k - 1] + longs[k - 1] + SAY_GAP_S[1])
    return begins, max(0.0, begins[-1] + longs[-1] - seconds) if begins else 0.0


def _stale_after(conn: sqlite3.Connection, film_id: str, n: int) -> None:
    """Scene `n` has been filmed anew: the filmed scenes that go on from it - the chain of «продолжение» and
    «к фото» right after it - began with a frame that is no more: stale."""
    for scene in conn.execute("SELECT n, mode, status FROM film_scenes WHERE film_id = ? AND n > ? ORDER BY n",
                              (film_id, n)).fetchall():  # fmt: skip
        if scene["mode"] not in ("continue", "frames"):
            break
        if scene["status"] == "done":
            conn.execute("UPDATE film_scenes SET status = 'stale' WHERE film_id = ? AND n = ?", (film_id, scene["n"]))


def kept(conn: sqlite3.Connection) -> set[str]:
    """What the cleanup of old pictures leaves in data/media (hub/retention.py): the beginnings of the names of the
    films' own files (film-<id>) and of their scenes' clips with what lies beside them (the job's id)."""
    names = {f"film-{row[0]}" for row in conn.execute("SELECT id FROM films")}
    lipped = {str(heard_of(row[0]).get("job") or "") for row in conn.execute(
        "SELECT lips FROM film_scenes WHERE lips != ''")} - {""}  # (57.4) the clips with their lips made  # fmt: skip
    # («мелочи» С9) a scene's take before the new one being filmed: given back if that one does not come out
    before = {str(heard_of(row[0]).get("job_id") or "") for row in conn.execute(
        "SELECT before FROM film_scenes WHERE before != ''")} - {""}  # fmt: skip
    clips = {row[0] for row in conn.execute("SELECT job_id FROM film_scenes WHERE job_id IS NOT NULL")}
    # (63.1а) the takes that lie beside a scene's own: the person may still choose one
    takes = {t["job"] for row in conn.execute("SELECT takes FROM film_scenes WHERE takes != ''")
             for t in takes_of(row[0], old=True)}  # fmt: skip
    return names | lipped | before | clips | takes


def service_jobs(conn: sqlite3.Connection, film_id: str | None = None) -> set[str]:
    """(63.1и; DirectorIssues, problem 38) The films' clips - one film's, (64.7) when it is named - that are no videos
    of the Studio's list: a scene's takes beside the one it has, its take before while a new one is filmed, its clip
    with the lips made - they are the film's own, shown in «Режиссёр». A scene's own clip is a video of the Studio's,
    as it was."""
    hidden: set[str] = set()
    rows = conn.execute("SELECT job_id, takes, lips, before FROM film_scenes WHERE (takes != '' OR lips != '' OR "
                        "before != '') AND film_id = COALESCE(?, film_id)", (film_id,)).fetchall()  # fmt: skip
    for job_id, takes, lips, before in rows:
        hidden |= {t["job"] for t in takes_of(takes, old=True) if t["job"] != job_id}
        hidden |= {str(heard_of(lips).get("job") or ""), str(heard_of(before).get("job_id") or "")}
    return hidden - {""}


def _stale_or_back(conn: sqlite3.Connection, film_id: str, n: int) -> None:
    """(63.1а) Scene `n` has another of its takes now. The filmed scenes that go on from it - the chain of
    «продолжение» and «к фото» right after it - are stale, as after a take filmed anew (`_stale_after`); but one
    whose clip went on from this very take is the scene's again: the person chose the take back."""
    rows = conn.execute("SELECT n, mode, status, job_id, takes FROM film_scenes WHERE film_id = ? AND n >= ? "
                        "ORDER BY n", (film_id, n)).fetchall()  # fmt: skip
    before = rows[0]["job_id"] if rows else None
    for scene in rows[1:]:
        if scene["mode"] not in ("continue", "frames"):
            break
        own = next((t for t in takes_of(scene["takes"]) if t["job"] == scene["job_id"]), None)
        goes_on = own is not None and own.get("from") == before
        if scene["status"] in ("done", "stale"):
            conn.execute("UPDATE film_scenes SET status = ? WHERE film_id = ? AND n = ?",
                         ("done" if goes_on else "stale", film_id, scene["n"]))  # fmt: skip
        # what goes on from a stale scene is stale, whatever it began with
        before = scene["job_id"] if goes_on else None


def one_at_a_time(method: Callable[..., Awaitable[Any]]) -> Callable[..., Awaitable[Any]]:
    """A film's change, one at a time for a film - from the look at its status to the status written (the Studio's
    audit, Б19: «a film has no queue»). A film at work refuses another by its status - and the status was looked at,
    other things were awaited (the video model, the pieces of sound, a file of music copied), and only then written:
    two «Снять» or two «Собрать» in the same instant both began, and a change begun before «Собрать» landed in the
    middle of the join. What goes on in the background after the status is written is not held."""

    @functools.wraps(method)
    async def held(self: Director, film_id: str, *args: Any, **kwargs: Any) -> Any:
        async with self._locks.setdefault(film_id, asyncio.Lock()):
            return await method(self, film_id, *args, **kwargs)

    return held


class Director:
    """The films' service: a film begun, changed and deleted (`create`, `change`, `remove`), its storyboard asked
    of the director's model (`write`) and changed by hand (`edit_scene`), its scenes filmed (`shoot`, `stop`) and
    joined into one MP4 (`join`). What takes long goes on in the background, the film's changes told by
    `film.changed`."""

    def __init__(self, db: Database, bus: EventBus, judge: Judge, studio: visual.Visual, sound: Sound):
        self._db = db
        self._bus = bus
        self._judge = judge
        self._studio = studio
        self._sound = sound  # the voice, music and a scene's sounds (53)
        self.media = studio.media
        self._stops: dict[str, asyncio.Event] = {}  # «Стоп» of a film's question or filming
        self._tasks: dict[str, asyncio.Task] = {}  # the films at work in the background: written, shot, joined
        self._locks: dict[str, asyncio.Lock] = {}  # a film's change, one at a time (`one_at_a_time`)
        self._heard = 0  # (64.9) sounds heard and judged so far: a joining counts its own by the difference
        self._waits_chat: set[str] = set()  # («доделки», after П11) films whose sound waits for a local answer
        self._making: dict[str, str] = {}  # (63.2б) films a piece of whose sound alone is being made: "music"
        self._telling: dict[str, int] = {}  # (64.0) films a scene of which is being described: its number
        self._picking: set[str] = set()  # (64.2) films whose models the director is choosing
        self._putting: set[str] = set()  # (64.11) films whose lines are being put into another language
        self._advising: set[str] = set()  # (64.12) films the director is giving its advice of
        # (64.2) this computer's memory as a model may have it (Installer.space): «Авто» takes no video model that does
        # not fit; None - not known
        self.space: Callable[[], dict[str, Any]] | None = None

    def shown(self, found: dict[str, Any]) -> dict[str, Any]:
        """A film as the window is told it and reads it: its row and («доделки», after П11) `waits` - "chat" while its
        sound waits for a local chat's answer to end before the models are unloaded; "" - nothing. It said «делаю
        звук и склеиваю ролик…» all the while. (63.2б) `making` - "music" while its music alone is made to be heard
        (`tune`): the film is «joining» then, and nothing is joined. (64.0) `telling` - the scene the director writes
        the full description of now, 0 - none. (64.2) `picking` - the director is choosing the film's models.
        (64.11) `putting` - the narrator's lines are being put into another language. (64.12) `advising` - the
        director is saying how it would make the film."""
        film_id = found.get("id")
        return found | {"waits": "chat" if film_id in self._waits_chat else "",
                        "making": self._making.get(film_id, ""), "telling": self._telling.get(film_id, 0),
                        "picking": film_id in self._picking, "putting": film_id in self._putting,
                        "advising": film_id in self._advising}  # fmt: skip

    async def start(self) -> int:
        """Films a stopped hub left being written, shot or joined are ready again - the scenes not filmed are
        «not filmed»: «Продолжить» goes on from them. How many. («Мелочи» С9) A scene that was being filmed anew has
        its take before back (`before`), when its clip is here - as `_take` gives it back to a take that does not
        come out."""

        def mend(conn: sqlite3.Connection) -> int:
            left = [
                r[0] for r in conn.execute("SELECT id FROM films WHERE status IN ('writing', 'filming', 'joining')")
            ]
            for film_id in left:
                has = conn.execute("SELECT 1 FROM film_scenes WHERE film_id = ?", (film_id,)).fetchone()
                update_film(conn, film_id, status="ready" if has else "draft", checking=0,
                            error=tr("хаб перезапускался — «Продолжить» снимет то, что не снято"))  # fmt: skip
            self._unfilming(conn)
            return len(left)

        return await self._db.acall(mend)

    def _unfilming(self, conn: sqlite3.Connection, film_id: str | None = None) -> None:
        """The scenes left «filming» - of this film, or of every film -, when no shooting goes on for them: a hub that
        stopped (`start`), a shooting that failed inside («доделки» П10, `_shoot`). One being filmed anew has its take
        before back (`before`), when its clip is here - as `_take` gives it back to a take that does not come out; the
        others are «not filmed»; `before` is cleared."""
        only, args = (" AND film_id = ?", (film_id,)) if film_id is not None else ("", ())
        for scene in conn.execute("SELECT film_id, n, before FROM film_scenes WHERE status = 'filming' AND "
                                  "before != ''" + only, args).fetchall():  # fmt: skip
            was = heard_of(scene["before"])
            clip = None
            with contextlib.suppress(ValueError):  # a row that cannot be read: the scene is «not filmed»
                clip = visual.job(conn, str(was.get("job_id") or ""))
            if clip is not None and self._studio.file(clip) is not None:
                update_scene(conn, scene["film_id"], scene["n"], **{k: was[k] for k in BEFORE if k in was},
                             error="")  # fmt: skip
        conn.execute("UPDATE film_scenes SET status = 'new', error = '' WHERE status = 'filming'" + only, args)
        conn.execute("UPDATE film_scenes SET before = '' WHERE before != ''" + only, args)

    async def close(self) -> None:
        """The hub stops: a film's question is let go, the film being shot is stopped, its scene's job with it, and
        a film being joined - ffmpeg killed (С8); what is not stopped so is cancelled, and `start` puts the film
        right."""
        for film_id, task in list(self._tasks.items()):
            if (stop := self._stops.get(film_id)) is not None:
                stop.set()
            else:
                task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task

    async def _changed(self, film_id: str, **fields: Any) -> dict[str, Any]:
        def write(conn: sqlite3.Connection) -> dict[str, Any] | None:
            if fields:
                update_film(conn, film_id, **fields)
            return film(conn, film_id)

        found = await self._db.acall(write)
        if found is not None:
            found = self.shown(found)
            await self._bus.publish("film.changed", {"film": found}, persist=False)
        return found

    async def _film(self, film_id: str) -> dict[str, Any]:
        found = await self._db.acall(lambda conn: film(conn, film_id))
        if found is None:
            raise DirectorError(tr("нет такого фильма"), 404)
        if found["status"] in ("writing", "filming", "joining"):
            raise DirectorError(tr("фильм занят: дождитесь конца или нажмите «Стоп»"))
        return found

    async def _picture(self, spec: dict[str, Any]) -> bytes | None:
        """The product's photo a request brings - a PNG sent (photo_png, base64), a picture of the Studio's (from_job;
        a video - its last frame) or a chat's (from_blob) - or None."""
        try:
            return await self._studio.source({"from_png": spec.get("photo_png"), "from_job": spec.get("from_job"),
                                              "from_blob": spec.get("from_blob")})  # fmt: skip
        except visual.VisualError as exc:
            raise DirectorError(str(exc), exc.status) from None

    async def _keep_photo(self, film_id: str, data: bytes) -> str:
        """The product's photo beside the film: film-<id>-photo-<x>.png. («Доделки» П8) A new name each time: one name
        a month was written over the old photo before the film's row - a change that failed after it left the film
        with the new picture under the old name."""
        name = f"{datetime.now(UTC):%Y-%m}/film-{film_id}-photo-{uuid.uuid4().hex[:6]}.png"
        await asyncio.to_thread(visual.save, self.media / name, data)
        return name

    def own(self, name: str) -> Path | None:
        """A film's own file - its photo, the joined film - by the name the film keeps; None - it is not there."""
        path = self.media / name if name else None
        return path if path is not None and path.is_file() else None

    def _unlink(self, film_id: str, pattern: str, keep: Path | None = None,
                spare: tuple[tuple[str, ...], set[str]] = ((), set())) -> None:  # fmt: skip
        """The film's own files of this kind gone, but `keep` and what `spare` names (`improved`: names that begin
        so, and files by their names in data/media) (blocking). One a player holds open stays - until the next
        time, or the cleanup of old pictures."""
        starts, names = spare
        for path in self.media.glob(f"*/film-{film_id}-{pattern}"):
            if path == keep or (starts and path.name.startswith(starts)):
                continue
            if path.relative_to(self.media).as_posix() in names:
                continue
            with contextlib.suppress(OSError):
                path.unlink()

    async def create(self, spec: dict[str, Any]) -> dict[str, Any]:
        """A film begun (50.8): {idea, seconds, shape, director, model, checks, sound, voice, music, music_words}
        and the product's photo, if there is one (`_picture`). A draft, no scenes yet. (Problem 156, Ф3) The photo is
        kept first, under the film's number chosen beforehand, and the film is written with its name in one step:
        the row was written first, and a photo not kept left a film begun without it, a row that did not take the
        photo's name left the photo on the disk - neither stays now."""
        idea = str(spec.get("idea") or "").strip()
        if not idea:
            raise DirectorError(tr("нужна идея ролика: о чём он"), 422)
        # (64.12) 0 - the director says how long; (64.8) a Mac checks the length the film is kept with
        seconds = int(spec["seconds"] if spec.get("seconds") is not None else film_advice.USUAL_S)
        limits = await self._limits(seconds)
        if limits == CHIP:  # before its storyboard is written (M3.1): none here films it soon enough
            named = str(spec.get("model") or "")
            models = await self._db.acall(lambda conn: visual.installed(conn, "video"))
            models = [m for m in models if not named or m["model_id"] == named]
            if models and all(m["vae_cpu"] for m in models):
                raise DirectorError(tr(MAC_FILM_WORDS))
        added = self._added(spec)
        if added.get("music") == "file":
            raise DirectorError(tr("свой файл музыки добавляется к начатому фильму"), 422)
        photo = await self._picture(spec)
        film_id = new_film_id()
        kept = await self._keep_photo(film_id, photo) if photo is not None else ""
        try:
            made = await self._db.acall(lambda conn: new_film(
                conn, idea=idea, shape=str(spec.get("shape") or "wide"),
                seconds=seconds,
                photo=kept, director=str(spec.get("director") or ""), model_id=str(spec.get("model") or ""),
                checks=spec.get("checks") is not False, sound=spec.get("sound") is not False, film_id=film_id,
                **added))  # fmt: skip
        except BaseException:
            if kept:
                with contextlib.suppress(OSError):
                    await asyncio.to_thread((self.media / kept).unlink, True)
            raise
        if spec.get("retakes") is False:  # (63.1г) its look only marks the scenes
            await self._db.acall(lambda conn: update_film(conn, film_id, retakes=0))
        return await self._changed(made["id"])

    async def _limits(self, seconds: float = 0.0, scenes: list[dict[str, Any]] | None = None,
                      fps: float = 0.0) -> Limits:  # fmt: skip
        """(64.8) How long a film may be on this computer. One of so many `seconds` - or of these `scenes`, filmed at
        `fps`: written on a Windows computer, or before - that is longer than a Mac's chip films is refused in words."""
        limits = CHIP if await self._studio.on_chip() else USUAL
        longest = max(((s["frames"] - 1) / fps for s in scenes or ()), default=0.0)
        if limits == CHIP and (seconds > limits.film_s[1] or len(scenes or ()) > limits.scenes[1]
                               or longest > limits.scene_s[1] + 0.05):  # fmt: skip
            raise DirectorError(tr(MAC_LONG_WORDS, film=limits.film_s[1], scenes=limits.scenes[1],
                                   scene=decimal(f"{limits.scene_s[1]:g}")), 422)  # fmt: skip
        return limits

    async def _after(self, asked: Any) -> str:
        """(63.1к) What a film's joined video is improved by, by itself, as its row keeps it - JSON {size, motion},
        '' - nothing: `size` and `motion` as «Улучшить ролик» takes them (`Visual.improve`). Not such an
        improvement, or its part is not here - refused when it is chosen, not when the film is joined."""
        asked = asked if isinstance(asked, dict) else {}
        size, motion = asked.get("size") or None, asked.get("motion") or None
        if size not in (None, *enhance.SIZES) or motion not in (None, *enhance.MOTIONS):
            raise DirectorError(tr("нет такого улучшения"), 422)
        for part in (size, "smooth" if motion else None):
            if part and (self._studio.enhance is None or not await self._studio.enhance.ready(part)):
                raise DirectorError(tr("«{part}» не установлено: «Улучшить ролик» → «Скачать»",
                                       part=tr(enhance.PARTS[part]["name"])), 422)  # fmt: skip
        kept = {k: v for k, v in (("size", size), ("motion", motion)) if v}
        return json.dumps(kept) if kept else ""

    @staticmethod
    def _added(spec: dict[str, Any]) -> dict[str, Any]:
        """The added sound a request names (53.3, 53.4): the narrator's voice ('' - none), the music's kind and
        its description, the models that make them (64.1)."""
        fields: dict[str, Any] = {}
        if (voice := spec.get("voice")) is not None:
            if voice and not audio_cpp.known(voice):  # (88.1) the person's own voices too
                raise DirectorError(tr("нет такого голоса диктора"), 422)
            fields["voice"] = str(voice)
        if (music := spec.get("music")) is not None:
            if music not in MUSIC:
                raise DirectorError(tr("музыка — «нет», «по описанию» или «свой файл»"), 422)
            fields["music"] = music
        if spec.get("music_words") is not None:  # («доделки» П7) a longer one is refused, as a scene's texts (С6)
            fields["music_words"] = _within(spec["music_words"], visual.SOUND_WORDS)
        for part in SOUNDS:  # (64.1) which model makes it; '' - «Авто»
            if (model := spec.get(f"{part}_model")) is not None:
                if model and model not in audio_cpp.models_of(part):
                    raise DirectorError(tr("нет такой модели звука: {model}", model=model), 422)
                fields[f"{part}_model"] = str(model)
        return fields

    # the film's fields that change how its joined file sounds, and nothing of its scenes: another value of one
    # forgets the joined file alone (`change`)
    HEARD = ("voice", "music", "music_words", "music_db", "effects_db", "voice_tempo", "voice_tone", "voice_language",
             "subtitles", "bed_words")  # fmt: skip

    @staticmethod
    def _mixed(spec: dict[str, Any]) -> dict[str, Any]:
        """How the film's added sound is mixed, as a request names it (63.2а) - a film begun alone has it: the
        levels of its music and of its scenes' sounds, dB from the usual, within LEVEL_DB; (63.2в) the narrator's
        pace, within TEMPO, (64.7) and tone, of audio_cpp.TONES - '' for another, (64.11) and language, of
        tongues.NAMES - '' the idea's; one not known changes nothing."""
        fields: dict[str, Any] = {}
        for name in ("music_db", "effects_db"):
            if spec.get(name) is not None:
                fields[name] = round(min(LEVEL_DB[1], max(LEVEL_DB[0], float(spec[name]))), 1)
        if spec.get("voice_tempo") is not None:
            fields["voice_tempo"] = round(min(TEMPO[1], max(TEMPO[0], float(spec["voice_tempo"]))), 2)
        if spec.get("voice_tone") is not None:
            fields["voice_tone"] = spec["voice_tone"] if spec["voice_tone"] in audio_cpp.TONES else ""
        if spec.get("voice_language") in ("", *tongues.NAMES):
            fields["voice_language"] = spec["voice_language"]
        if spec.get("subtitles") is not None:  # (63.2з) the narrator's lines drawn into the picture
            fields["subtitles"] = int(bool(spec["subtitles"]))
        if spec.get("bed_words") is not None:  # (63.2ж) the sound of the surroundings under the whole film
            fields["bed_words"] = _within(spec["bed_words"], visual.SOUND_WORDS)
        return fields

    @staticmethod
    async def _music_source(path: str) -> Path:
        """The user's own music, a file on this computer (53.4): looked at - a sound, not too large."""
        source = Path(path)
        if source.suffix.lower() not in MUSIC_FILES or not await asyncio.to_thread(source.is_file):
            raise DirectorError(tr("файл музыки не найден или это не звук: {formats}",
                                   formats=", ".join(f[1:] for f in MUSIC_FILES)), 422)  # fmt: skip
        if (await asyncio.to_thread(source.stat)).st_size > MUSIC_BYTES:
            raise DirectorError(tr("файл музыки больше {mb} МБ", mb=MUSIC_BYTES >> 20), 413)
        return source

    async def _keep_music(self, film_id: str, source: Path) -> str:
        """The user's own music copied beside the film (53.4): film-<id>-own-<x>.<ext>. («Мелочи» С4) A copy that
        does not come out - a player holds the file, the disk is full - is said in words, and no half of it stays."""
        name = f"{datetime.now(UTC):%Y-%m}/film-{film_id}-own-{uuid.uuid4().hex[:6]}{source.suffix.lower()}"
        target = self.media / name
        try:
            await asyncio.to_thread(target.parent.mkdir, parents=True, exist_ok=True)
            await asyncio.to_thread(shutil.copyfile, source, target)
        except OSError as exc:
            with contextlib.suppress(OSError):
                await asyncio.to_thread(target.unlink, True)
            raise DirectorError(tr("файл музыки не скопирован: {error}", error=exc.strerror or exc)) from None
        return name

    @one_at_a_time
    async def change(self, film_id: str, spec: dict[str, Any]) -> dict[str, Any]:
        """The film's own changed (50.8) - only what `spec` names: idea, seconds, shape, director, model, fade, checks
        (51.1: whether its scenes are looked at), the photo (as `create` takes one; `photo: ""` - none). Another
        shape, photo or video model - the scenes filmed are of the film as it was: stale, the joined file forgotten;
        (64.1) under another video model they are fitted to it (`refitted`). Another model of a sound the film has -
        the joined file alone is forgotten.
        Its added sound (53.3, 53.4): voice, music, music_words, music_path - the user's own file, copied beside
        the film; another of them - the joined file is of the film as it sounded: forgotten, the scenes stay."""
        found = await self._film(film_id)
        fields = {k: spec[k] for k in ("idea", "seconds", "shape", "director", "fade") if spec.get(k) is not None}
        if fields.get("seconds", found["seconds"]) != found["seconds"]:
            await self._limits(fields["seconds"])
        fields |= self._added(spec) | self._mixed(spec)
        # (64.11) the narrator is to read in another language: lines not written in it yet are put into it first, by the
        # director - the film has the language together with its lines, once they are there
        into = fields.get("voice_language", found["voice_language"])
        puts = into != found["voice_language"] and any(
            s["say"] and into not in says_of(found, s) for s in found["scenes"])  # fmt: skip
        if puts:
            del fields["voice_language"]
            await self._asked_model(found)
        # («мелочи» С4) the user's own music is looked at here and copied last, just before the film is written: it
        # was copied first, and a check after it refused the change - the copy stayed nobody's, kept with the film
        music = await self._music_source(str(spec["music_path"])) if spec.get("music_path") else None
        if music is not None:
            fields["music"] = "file"
        if fields.get("music", found["music"]) == "file" and music is None and not found["music_file"]:
            raise DirectorError(tr("выберите файл музыки"), 422)
        heard = music is not None or any(k in fields and fields[k] != found[k] for k in self.HEARD)
        has = {"voice": found["voice"], "music": found["music"] == "made",
               "effects": found["sound"] or found["bed_words"]}  # fmt: skip
        heard = heard or any(has[p] and sounds_by(found | fields, p) != sounds_by(found, p) for p in SOUNDS)
        heard = heard or any(other_made(s, fields.get("effects_model", "")) for s in found["scenes"])  # (64.2)
        if "idea" in fields:
            fields["idea"] = str(fields["idea"]).strip()
            if not fields["idea"]:
                raise DirectorError(tr("нужна идея ролика: о чём он"), 422)
        if spec.get("appearance") is not None:  # (64.0) the scenes described from now on are described with it
            fields["appearance"] = _within(spec["appearance"], TEXT_CHARS["appearance"])
        if spec.get("model") is not None:
            fields["model_id"] = str(spec["model"])
        if spec.get("checks") is not None:
            fields["checks"] = int(bool(spec["checks"]))
        if spec.get("retakes") is not None:  # (63.1г) the scenes filmed stay: the next look does so
            fields["retakes"] = int(bool(spec["retakes"]))
        if spec.get("after") is not None:  # (63.1к) the film joined already stays: the next join does so
            fields["after"] = await self._after(spec["after"])
        if spec.get("sound") is not None:  # (52.6) the scenes filmed stay as they are: the next ones are filmed so
            fields["sound"] = int(bool(spec["sound"]))
        # (63.1ж; DirectorIssues, problem 13) unless the person says with the switch that they are to be filmed anew
        reshoot = bool(spec.get("reshoot")) and "sound" in fields and bool(fields["sound"]) != found["sound"]
        photo = await self._picture(spec)
        if photo is None and spec.get("photo") == "":
            fields["photo"] = ""
        look = photo is not None or "photo" in fields or fields.get("shape", found["shape"]) != found["shape"]
        # (64.1) whether another video model films it now - as the film stands, not as it is named: «Авто» and the model
        # «Авто» took are one
        pictured = photo is not None or bool(fields.get("photo", found["photo"]))
        # (64.2) a part of sound the film has from now on, left to «Авто»: what it takes is the film's at once
        now = found | fields
        new = tuple(p for p in SOUNDS if p in needs(now) and not took(now, p)) if found["scenes"] else ()
        # (64.7) and the voice, left to «Авто», of a film whose narrator is to read in another tone, (64.11) or language
        reads = any(now[k] != found[k] for k in ("voice_tone", "voice_language"))
        if found["scenes"] and now["voice"] and reads and "voice" not in new:
            new = (*new, "voice")
        if new and (taken := await self._ruled(now, await self._offers(now, new))):
            fields["chosen"] = json.dumps(found["chosen"] | taken)
        models = await self._db.acall(lambda conn: visual.installed(conn, "video"))
        was = film_model(models, bool(found["photo"]), found["model_id"], took(found, "video"))
        will = film_model(models, pictured, fields.get("model_id", found["model_id"]), took(found, "video"))
        other = will is not None and (was is None or was["model_id"] != will["model_id"])
        look = look or reshoot or other or (will is None and fields.get("model_id", "") not in ("", found["model_id"]))

        def write(conn: sqlite3.Connection) -> None:
            update_film(conn, film_id, **fields, **({"file": ""} if look or heard else {}))
            for scene in found["scenes"] if other else ():
                update_scene(conn, film_id, scene["n"], **refitted(scene, found, pictured, was, will))
            if fields.get("voice_language", found["voice_language"]) != found["voice_language"]:
                for scene in found["scenes"]:  # (64.11) its lines in the language now; those before are kept
                    if scene["say"]:
                        kept = says_of(found, scene)
                        update_scene(conn, film_id, scene["n"], say=kept[into],
                                     says=json.dumps(kept, ensure_ascii=False))  # fmt: skip
            if other:
                update_film(conn, film_id, fps=int(will["clip"]["fps"]))
            if look:
                conn.execute("UPDATE film_scenes SET status = 'stale' WHERE film_id = ? AND status = 'done'",
                             (film_id,))  # fmt: skip
                # (63.1а) the takes are of the film as it looked
                for n, takes, own in conn.execute("SELECT n, takes, job_id FROM film_scenes WHERE film_id = ? AND "
                                                  "takes != ''", (film_id,)).fetchall():  # fmt: skip
                    update_scene(conn, film_id, n, takes=outdated(takes, own))

        copied: list[Path] = []
        try:
            if photo is not None:
                fields["photo"] = await self._keep_photo(film_id, photo)
                copied.append(self.media / fields["photo"])
            if music is not None:
                fields["music_file"] = await self._keep_music(film_id, music)
                copied.append(self.media / fields["music_file"])
            await self._db.acall(write)
        except BaseException:  # not the film's: the copies go - («доделки» П8) the new photo's too
            for path in copied:
                with contextlib.suppress(OSError):
                    await asyncio.to_thread(path.unlink, True)
            raise
        for kept in ("photo", "music_file"):  # the file before: the film has another now
            if found[kept] and fields.get(kept, found[kept]) != found[kept]:
                with contextlib.suppress(OSError):
                    await asyncio.to_thread((self.media / found[kept]).unlink, True)
        return await (self._put_into(film_id, into) if puts else self._changed(film_id))

    async def _asked_model(self, found: dict[str, Any]) -> str:
        """The director's model - the film's, else the role's; none - refused."""
        if not (chosen := found["director"] or await self._db.acall(role_model)):
            raise DirectorError(tr("выберите модель для роли «Режиссёр»: «Модели» → «Роли»"), 422)
        return chosen

    async def _put(self, film: dict[str, Any], own: list[str], into: str, reads: str, seconds: float, voice: str,
                   chosen: str, stop: asyncio.Event) -> dict[str, Any]:  # fmt: skip
        """(64.11) The narrator's lines (`own`) asked of the director's model in the language `into` ('' - the idea's,
        `reads` - its code) for a film of so many `seconds`, read by this `voice`: {lines, tokens, cost_usd}; they did
        not come - no lines, and `failed` says why."""
        # the whole film: a line may begin before its scene (64.9); the rest is each line's breath and its edges
        letters = SAY_CPS * narrated(film, voice) * spoken.rate(reads)
        room, kept = letters * (seconds - SAY_BREATH_S * len(own)), []
        most = says_room(own, reads, letters=room, figures=in_figures(voice, reads))
        system, prompt, form = says_question(film["idea"], list(zip(own, most, strict=True)), into,
                                             in_figures(voice, reads))  # fmt: skip
        # (М4) a model on this computer thinks over a few lines for minutes, or without an end
        shorter = {"effort": LOOK_EFFORT, "max_tokens": LOOK_TOKENS} if self._judge.local(chosen) else {}
        try:
            return await self._judge.complete(
                chosen, system, prompt, says_reader(own, into, in_figures(voice, reads), room, kept),
                conversation_id=None, meta={"purpose": "director", "film_id": film["id"], "choice": "language"},
                form=form, timeout_s=WRITE_TIMEOUT_S, cancel=stop, **shorter)  # fmt: skip
        except JudgeError as exc:
            got = {"tokens": exc.tokens, "cost_usd": exc.cost_usd}
            if kept and not stop.is_set():  # it was asked for shorter lines only
                return got | {"lines": kept[0]}
            return got | {"failed": exc}

    async def _put_into(self, film_id: str, into: str) -> dict[str, Any]:
        """(64.11) The narrator's lines put into another language by the director's model, in the background; the film
        as it begins. Those a scene has in it already (`says`) are not asked for again. Once they are there the film
        changes its language (`change`); they did not come - it stays as it was, and its `error` says why. Inside the
        film's lock."""
        found = await self._film(film_id)
        chosen = await self._asked_model(found)
        lines = [s for s in found["scenes"] if s["say"] and into not in says_of(found, s)]
        fps = int(found["fps"] or 0) or int((await self.video_model(found))["clip"]["fps"])
        reads = into or tongues.one(found["idea"])
        now = found | {"voice_language": reads}
        voice = found["voice_model"] or next((m["id"] for m in film_models.sounds(
            "voice", await self._sound.here("voice"), self._text(found), found["voice_tone"], into)), "")  # fmt: skip
        # the film's own lines are put into it, not those that were put into another language before it
        own = [says_of(found, s).get("") or s["say"] for s in lines]
        seconds = sum(s["frames"] - 1 for s in found["scenes"]) / fps
        stop = self._stops[film_id] = asyncio.Event()
        self._putting.add(film_id)
        began = await self._changed(film_id, status="writing", error="", checking=0)

        async def ask() -> None:
            error = ""
            try:
                got = await self._put(now, own, into, reads, seconds, voice, chosen, stop)
                if (failed := got.get("failed")) is not None and not stop.is_set():
                    error = tr("реплики не переведены: {error}", error=failed)
            finally:
                self._stops.pop(film_id, None)
                self._putting.discard(film_id)

            def keep(conn: sqlite3.Connection) -> None:
                conn.execute("UPDATE films SET tokens = tokens + ?, cost_usd = round(cost_usd + ?, 6) WHERE id = ?",
                             (got["tokens"], got["cost_usd"], film_id))  # fmt: skip
                for scene, line in zip(lines, got.get("lines") or (), strict=False):
                    update_scene(conn, film_id, scene["n"],
                                 says=json.dumps(scene["says"] | {into: line}, ensure_ascii=False))  # fmt: skip

            async with self._locks.setdefault(film_id, asyncio.Lock()):
                await self._db.acall(keep)
                await self._changed(film_id, status="ready", error=error)
                if "lines" in got:
                    await Director.change.__wrapped__(self, film_id, {"voice_language": into})

        self._tasks[film_id] = asyncio.create_task(self._background(film_id, ask()))
        return began

    @one_at_a_time
    async def remove(self, film_id: str) -> None:
        """The film gone, its photo and its joined file with it, (64.7) and its scenes' spare takes, which were never
        videos of the Studio's list; its scenes' clips stay there - the cleanup of old pictures comes to them as to any
        other."""
        await self._film(film_id)
        # (the Studio's audit, А3) its improved videos are its own files, and their rows went on standing in the
        # Studio's «Последние» with nothing behind them: they go with the film - one that waits or goes on is
        # stopped first, so that it writes nothing into a film that is no more
        jobs = await self._db.acall(lambda conn: [r[0] for r in conn.execute(
            "SELECT id FROM visual_jobs WHERE film_id = ?", (film_id,))])  # fmt: skip
        stop = asyncio.Event()
        stop.set()
        for job_id in jobs:
            with contextlib.suppress(visual.VisualError):
                await self._studio.until_done(job_id, stop)
        spare = await self._db.acall(lambda conn: service_jobs(conn, film_id))
        await self._db.acall(lambda conn: delete_film(conn, film_id))
        await self._forget(spare)
        await asyncio.to_thread(self._unlink, film_id, "*")
        await self._db.acall(lambda conn: conn.execute("DELETE FROM visual_jobs WHERE film_id = ?", (film_id,)))
        for job_id in jobs:
            await self._bus.publish("visual.deleted", {"id": job_id}, persist=False)
        await self._bus.publish("film.deleted", {"id": film_id}, persist=False)
        self._locks.pop(film_id, None)  # one waiting for it has it still, and finds no film

    async def _forget(self, jobs: set[str]) -> None:
        """(64.7; DirectorIssues, problem 241) Clips no film has any use for now - spare takes of a scene that was
        changed and filmed anew, of a storyboard written anew, of a film deleted - are deleted from the Studio for good.
        One that cannot be - an improvement is being made from it, Windows holds its file - stays there, a video as any
        other."""
        for job_id in jobs - await self._db.acall(kept):
            try:
                await self._studio.remove(job_id)
            except visual.VisualError as exc:
                log.info("a spare take %s stays in the Studio: %s", job_id, exc)

    async def video_model(self, found: dict[str, Any]) -> dict[str, Any]:
        """The video model that films this film (`film_model`): the person's choice, else the one «Авто» took for it,
        else the first that films as the film needs."""
        models = await self._db.acall(lambda conn: visual.installed(conn, "video"))
        model = film_model(models, bool(found["photo"]), found["model_id"], took(found, "video"))
        if model is None and models:
            raise DirectorError(tr("выбранной модели видео на компьютере больше нет — выберите другую: «Модели "
                                   "фильма…»"), 404)  # fmt: skip
        if model is None:
            raise DirectorError(tr("модели видео нет — поставьте её: «Установка моделей» → «Рисовать»"), 404)
        if not can_film(model["modes"], bool(found["photo"])):
            raise DirectorError(tr("{name} снимает только по картинке — добавьте фото товара", name=model["name"]), 422)
        return model

    async def _makes(self, found: dict[str, Any], part: str) -> str:
        """(64.1) The model that makes a part of the film's sound now; '' - the one chosen, or any, is not here. (64.2)
        Of a part «Авто» has taken nothing for yet - the hub's rule (`film_models.sounds`)."""
        here, named = await self._sound.here(part), found[f"{part}_model"]
        if named:
            return named if named in here else ""
        if (kept := took(found, part)) in here:
            return kept
        return next(
            (
                m["id"]
                for m in film_models.sounds(part, here, self._text(found), found["voice_tone"], found["voice_language"])
            ),
            "",
        )

    @staticmethod
    def _text(found: dict[str, Any]) -> str:
        """(64.2) What a film's narrator reads, as far as it is known: the idea, and the lines written."""
        return " ".join([found["idea"], *(s["say"] for s in found["scenes"] if s["say"])])

    async def _offers(self, found: dict[str, Any], parts: tuple[str, ...]) -> dict[str, list[dict[str, Any]]]:
        """(64.2) The models «Авто» may take for these parts of the film - those the person has named none for -, the
        best by the hub's rule first; a part nothing here can make is not among them."""
        offers = {}
        for part in parts:
            if part == "video" and not found["model_id"]:
                space = await asyncio.to_thread(self.space) if self.space is not None else {}

                def read(conn: sqlite3.Connection, space: dict[str, Any] = space) -> tuple[Any, ...]:
                    return (visual.installed(conn, "video"), film_models.history(conn),
                            film_models.too_big(conn, space))  # fmt: skip

                models, known, big = await self._db.acall(read)
                offers[part] = film_models.videos(
                    models, found, known, made_sound=bool(await self._makes(found, "effects")),
                    fits=lambda model, big=big: model not in big,
                    about=await asyncio.to_thread(film_models.abouts))  # fmt: skip
            elif part in SOUNDS and not found[f"{part}_model"]:
                offers[part] = film_models.sounds(part, await self._sound.here(part), self._text(found),
                                                  found["voice_tone"], found["voice_language"])  # fmt: skip
        return {part: listed for part, listed in offers.items() if listed}

    async def _ruled(self, found: dict[str, Any], offers: dict[str, list[dict[str, Any]]]) -> dict[str, dict[str, Any]]:
        """(64.2) What the hub's rule takes of them, as the film keeps it (`chosen`): {part: {model, why, better - a
        voice not on this computer that would read this film better: {model, why}}}."""
        taken: dict[str, dict[str, Any]] = {}
        for part, listed in offers.items():
            taken[part] = {k: v for k, v in film_models.first(part, listed, found).items() if v}
            if part == "voice" and (better := film_models.better(await self._sound.here(part), self._text(found),
                                                                 found["voice_tone"],
                                                                 found["voice_language"])):  # fmt: skip
                taken[part]["better"] = better
        return taken

    async def _pick(self, found: dict[str, Any], chosen: str, offers: dict[str, list[dict[str, Any]]],
                    stop: asyncio.Event) -> dict[str, dict[str, str]]:  # fmt: skip
        """(64.2) The director's model asked which models make the film - of the parts there is a choice in: {part:
        {model, why}}. What it did not name a candidate for is not there, and nothing when it did not answer: the
        hub's rule stands, and the film goes on."""
        film_id, spent = found["id"], {"spent": 0.0}
        several = {part: listed for part, listed in offers.items() if len(listed) > 1}
        system, prompt, form = film_models.question(found, several)
        shorter = {"effort": LOOK_EFFORT, "max_tokens": LOOK_TOKENS} if self._judge.local(chosen) else {}
        self._picking.add(film_id)
        await self._changed(film_id)
        try:
            said = await self._judge.complete(chosen, system, prompt, film_models.reader(several), conversation_id=None,
                                              meta={"purpose": "director", "film_id": film_id, "choice": "models"},
                                              form=form, timeout_s=PICK_TIMEOUT_S, cancel=stop, **shorter)  # fmt: skip
        except JudgeError as exc:
            await self._paid(film_id, spent, getattr(exc, "tokens", 0), getattr(exc, "cost_usd", 0.0))
            log.info("film %s: its models are the hub's choice: %s", film_id, exc)
            return {}
        finally:
            self._picking.discard(film_id)
            await self._changed(film_id)
        await self._paid(film_id, spent, said["tokens"], said["cost_usd"])
        return {part: {k: v for k, v in pick.items() if v} for part, pick in said["picks"].items()}

    @staticmethod
    def _keeps(found: dict[str, Any], models: dict[str, str]) -> str:
        """(64.1; DirectorIssues, problem 266) What «Авто» has taken, as the film's row keeps it (`chosen`): as it was,
        and `models` - {part: model} - of the parts left to «Авто»; (64.2) the same model keeps the word why."""
        named = {"video": "model_id"} | {part: f"{part}_model" for part in SOUNDS}
        kept = found["chosen"] | {p: {"model": m} for p, m in models.items()
                                  if m and not found[named[p]] and took(found, p) != m}  # fmt: skip
        return json.dumps(kept) if kept else ""

    async def _photo(self, found: dict[str, Any]) -> list[dict[str, str]]:
        """The product's photo as a question's picture; none - an empty list."""
        if not found["photo"]:
            return []
        path = self.media / found["photo"]
        kind = await asyncio.to_thread(visual.picture_type, path)
        if kind is None:
            raise DirectorError(tr("фото товара уже удалено — добавьте его снова"), 404)
        data = await asyncio.to_thread(path.read_bytes)
        return [{"media_type": kind, "data": base64.b64encode(data).decode("ascii")}]

    async def _framed(self, found: dict[str, Any], model: dict[str, Any], *, fetch: bool = False,
                      ) -> list[dict[str, str]]:  # fmt: skip
        """(64.0) The product's photo as the film's scenes begin with it or end on it: cropped to their frame, as the
        engine crops it - a head whole in the photo may be a nose at the frame's edge."""
        images = await self._photo(found)
        width, height = video_size(found["shape"], False, model["clip"])
        for photo in images:
            if photo["media_type"] == "image/png":  # as the Studio films from
                whole = base64.b64decode(photo["data"])
                left = await self._studio.as_filmed(whole, width, height, fetch=fetch)
                photo["data"] = base64.b64encode(left).decode("ascii")
        return images

    async def _advised(self, found: dict[str, Any], chosen: str, images: list[dict[str, str]],
                       stop: asyncio.Event) -> dict[str, Any]:  # fmt: skip
        """(64.12) The director's model asked how it would make this film (hub/film_advice.py): {advice: {of - the idea
        it was asked of, aspect: {value, why}}, tokens, cost_usd}; JudgeError - no such answer. Meanwhile the film is
        `advising`."""
        film_id, tongue = found["id"], tongue_of(found)
        voice = await self._makes(found, "voice") if found["voice"] else ""
        cps = SAY_CPS * narrated(found, voice) * spoken.rate(tongue)

        def paced(conn: sqlite3.Connection) -> float | None:
            """Seconds of filming a second of this film takes here; None - not filmed by its model yet."""
            model = film_model(visual.installed(conn, "video"), bool(found["photo"]), found["model_id"],
                               took(found, "video"))  # fmt: skip
            pace = film_models.history(conn).get(model["model_id"], {}).get("pace") if model else None
            width, height = video_size(found["shape"], False, model["clip"]) if model else (0, 0)
            return pace * width * height / 1e6 if pace else None

        pace = await self._db.acall(paced)
        system, prompt, form = film_advice.question(found, tongue=tongue, cps=cps, pace=pace, photo=bool(images))
        read = film_advice.reader(found, shortest=film_advice.least(found, tongue, cps))
        shorter = {"effort": LOOK_EFFORT, "max_tokens": LOOK_TOKENS} if self._judge.local(chosen) else {}
        self._advising.add(film_id)
        await self._changed(film_id)
        try:
            got = await self._judge.complete(chosen, system, prompt, read, conversation_id=None,
                                             meta={"purpose": "director", "film_id": film_id, "choice": "advice"},
                                             form=form, images=images or None, timeout_s=ADVICE_TIMEOUT_S, cancel=stop,
                                             **shorter)  # fmt: skip
        finally:
            self._advising.discard(film_id)
        return got | {"advice": {"of": found["idea"]} | got["advice"]}

    async def advise(self, film_id: str, *, background: bool = False) -> dict[str, Any]:
        """(64.12) «Совет режиссёра»: how the director would make the film - its length, its frame, its voice and
        music, the idea told fuller -, kept with the film (`advice`): the person takes what they like of it, nothing is
        changed by itself. The film as it is then - or, in the `background`, as it begins to be advised; what did not
        come out is the film's `error`, and the advice before stays."""
        async with self._locks.setdefault(film_id, asyncio.Lock()):
            found = await self._film(film_id)
            chosen = await self._asked_model(found)
            images = await self._photo(found)
            stop = self._stops[film_id] = asyncio.Event()
            self._advising.add(film_id)
            began = await self._changed(film_id, status="writing", error="", checking=0)

        async def ask() -> dict[str, Any]:
            fields, spent = {}, (0, 0.0)
            try:
                got = await self._advised(found, chosen, images, stop)
                fields["advice"] = json.dumps(got["advice"], ensure_ascii=False)
                spent = (got["tokens"], got["cost_usd"])
            except JudgeError as exc:
                spent = (getattr(exc, "tokens", 0), getattr(exc, "cost_usd", 0.0))
                fields["error"] = "" if stop.is_set() else tr("совет не получился: {error}", error=exc)
            finally:
                self._stops.pop(film_id, None)
                self._advising.discard(film_id)
            await self._paid(film_id, {"spent": 0.0}, *spent)
            return await self._changed(film_id, status="ready" if found["scenes"] else "draft", **fields)

        if not background:
            return await ask()
        self._tasks[film_id] = asyncio.create_task(self._background(film_id, ask()))
        return began

    async def _long(self, found: dict[str, Any], chosen: str, images: list[dict[str, str]],
                    stop: asyncio.Event) -> int:  # fmt: skip
        """(64.12) How long a film is whose length is left to the director, in seconds: by the advice given of this idea
        already, else it is asked now, and its advice is the film's; it did not answer - as long as a film usually is,
        and no shorter than its narrator needs."""
        if known := film_advice.length_of(found["advice"], found["idea"]):
            return known
        try:
            got = await self._advised(found, chosen, images, stop)
        except JudgeError as exc:
            await self._paid(found["id"], {"spent": 0.0}, getattr(exc, "tokens", 0), getattr(exc, "cost_usd", 0.0))
            log.info("film %s: its length is the hub's: %s", found["id"], exc)
            tongue = tongue_of(found)
            voice = await self._makes(found, "voice") if found["voice"] else ""
            cps = SAY_CPS * narrated(found, voice) * spoken.rate(tongue)
            return film_advice.usual(film_advice.least(found, tongue, cps))
        await self._paid(found["id"], {"spent": 0.0}, got["tokens"], got["cost_usd"])
        await self._changed(found["id"], advice=json.dumps(got["advice"], ensure_ascii=False))
        return int(got["advice"]["length"]["value"])

    async def write(self, film_id: str, *, timeout_s: float = WRITE_TIMEOUT_S,
                    background: bool = False) -> dict[str, Any]:  # fmt: skip
        """«Собрать сценарий» (50.6): the director's model - the film's, else the role's - is asked for the scenes
        with the idea, the length and the photo; they replace the film's scenes. The film as it is then - or, in the
        `background` (50.8: the window's), as it begins: what could not be asked is refused at once, what the
        director did not answer is the film's `error`. (64.2) First, where «Авто» has more than one model to take for a
        part of the film, the director chooses: the storyboard is written for the video model taken. (64.12) And before
        that, of a film with no length named, it says how long the film is."""
        # (the Studio's audit, Б19) one at a time from the look at the film to «writing» - not while the director
        # is asked: another change in that time is refused at once, «фильм занят», not kept waiting for the answer
        async with self._locks.setdefault(film_id, asyncio.Lock()):
            found = await self._film(film_id)
            limits = await self._limits(found["seconds"])
            has = bool(found["scenes"])
            found = found | {"chosen": {}, "scenes": []}  # (64.1) written anew: «Авто» takes its models anew
            offers = await self._offers(found, needs(found))
            found["chosen"] = await self._ruled(found, offers)
            model = await self.video_model(found)
            chosen = found["director"] or await self._db.acall(role_model)
            if not chosen:
                raise DirectorError(tr("выберите модель для роли «Режиссёр»: «Модели» → «Роли»"), 422)
            images = await self._framed(found, model)
            stop = self._stops[film_id] = asyncio.Event()
            began = await self._changed(film_id, status="writing", error="")

        async def asked() -> tuple[bool, dict[str, Any]]:
            """(64.2) The models taken, then the storyboard asked for them: (whether the scenes are described one by
            one after it, what `reader` read)."""
            nonlocal model, images
            if not found["seconds"]:
                found["seconds"] = await self._long(found, chosen, images, stop)
            if any(len(listed) > 1 for listed in offers.values()):
                picks = await self._pick(found, chosen, offers, stop)
                for part, pick in picks.items():  # the hub's word why stays only of the model the hub took too
                    ruled = found["chosen"][part]
                    stays = ruled if ruled["model"] == pick["model"] else {k: ruled[k] for k in ruled if k == "better"}
                    found["chosen"][part] = stays | pick
                if picks.get("video", {}).get("model", model["model_id"]) != model["model_id"]:
                    model = await self.video_model(found)
                    images = await self._framed(found, model)
            # (52.6) what is heard - asked of a film with sound: its video model films it, or (53.4) the engine of
            # sound makes it for the scenes filmed without
            loud = bool(found["sound"]) and (bool(model.get("sound")) or bool(await self._makes(found, "effects")))
            # the music's description is the director's only while the film has none: the user's own words stay
            tune = found["music"] == "made" and not found["music_words"]
            # (64.0) a video model that wants full descriptions: the scenes are described one by one after it
            recipe = film_prompts.recipe(model)
            full = any(recipe.words(m) for m in scene_modes(model["modes"], bool(images)))
            asks = {"sound": loud, "say": bool(found["voice"]), "music": tune, "appearance": full}
            voice = await self._makes(found, "voice") if found["voice"] else ""
            tongue, pace = tongue_of(found), narrated(found, voice)
            system, prompt, form = question(
                found["idea"], found["seconds"], found["shape"], model["modes"], bool(images), **asks,
                pace=pace * spoken.rate(tongue), tongue=found["voice_language"],
                figures=in_figures(voice, tongue), limits=limits)  # fmt: skip
            read = reader(clip=model["clip"], modes=model["modes"], photo=bool(images), seconds=found["seconds"],
                          told=lambda lines: told_s(lines, tongue, pace), idea=tongues.one(found["idea"]),
                          tongue=found["voice_language"],
                          lost=lambda lines: unsaid(found["idea"], lines, tongue), **asks, limits=limits)  # fmt: skip
            if stop.is_set():
                raise JudgeError("stopped")
            got = await self._judge.complete(chosen, system, prompt, read, conversation_id=None,
                                             meta={"purpose": "director", "film_id": film_id}, form=form,
                                             images=images or None, cancel=stop,
                                             timeout_s=timeout_s * max(1.0, found["seconds"] / 60))  # fmt: skip
            spoke = [s for s in got["scenes"] if s["say"]]
            if got["foreign"] and spoke:  # (64.12) twice in another language: put into the narrator's, as a film's are
                put = await self._put(found, [s["say"] for s in spoke], found["voice_language"], tongue,
                                      sum(s["frames"] - 1 for s in got["scenes"]) / int(model["clip"]["fps"]), voice,
                                      chosen, stop)  # fmt: skip
                got |= {k: got[k] + put[k] for k in ("tokens", "cost_usd")}
                for scene, line in zip(spoke, put.get("lines") or (), strict=False):
                    scene["say"] = line
                if put.get("failed") is not None and not stop.is_set():
                    got["notes"].append(tr("реплики не переведены: {error}", error=put["failed"]))
            return full, got

        async def ask() -> dict[str, Any]:
            try:
                full, got = await asked()
            except (JudgeError, DirectorError) as exc:
                words = tr("сценарий не получился: {error}", error=exc)
                await self._changed(film_id, status="ready" if has else "draft",
                                    error="" if stop.is_set() else words)  # fmt: skip
                self._stops.pop(film_id, None)
                raise DirectorError(words, 502) from None
            except BaseException:
                self._stops.pop(film_id, None)
                raise

            spare: set[str] = set()  # (64.7) the takes of the storyboard before

            def keep(conn: sqlite3.Connection) -> None:
                spare.update(service_jobs(conn, film_id))
                set_scenes(conn, film_id, got["scenes"])
                spent = conn.execute("SELECT tokens, cost_usd FROM films WHERE id = ?", (film_id,)).fetchone()
                update_film(
                    conn,
                    film_id,
                    status="writing" if full else "ready",
                    error="; ".join(got["notes"]),
                    director=chosen,
                    file="",
                    appearance=got["appearance"],
                    chosen=self._keeps(found, {"video": model["model_id"]}),
                    fps=int(model["clip"]["fps"]),
                    tokens=spent["tokens"] + got["tokens"],
                    cost_usd=round(spent["cost_usd"] + got["cost_usd"], 6),
                    seconds=found["seconds"],  # (64.12) the director's own, when nobody else had said it
                    **({"music_words": got["music_words"]} if got.get("music_words") else {}),
                )

            try:
                await self._db.acall(keep)
                await self._forget(spare)
                began = await self._changed(film_id)
                if not full:
                    return began
                # (64.0б) the scenes whose first frame is here already; one that goes on from the scene before is
                # described once that scene is filmed (`_shoot`)
                tells = self._tells()
                for n, scene in enumerate(got["scenes"], start=1):
                    if scene["mode"] in ("picture", "text"):
                        await self._describe(film_id, model, n, tells, stop)
                said = [*got["notes"], undescribed(tells)]
            finally:
                self._stops.pop(film_id, None)
            return await self._changed(film_id, status="ready", error="; ".join(s for s in said if s))

        if not background:
            return await ask()
        self._tasks[film_id] = asyncio.create_task(self._background(film_id, ask()))
        return began

    async def _background(self, film_id: str, work: Awaitable[Any]) -> None:
        """A film's work that goes on after the answer: what it could not do is the film's `error` already."""
        try:
            await work
        except DirectorError:
            pass
        except Exception:
            log.exception("film %s", film_id)
            has = await self._db.acall(lambda conn: conn.execute(
                "SELECT 1 FROM film_scenes WHERE film_id = ?", (film_id,)).fetchone())  # fmt: skip
            await self._changed(film_id, status="ready" if has else "draft",
                                error=tr("внутренняя ошибка хаба — подробности в журнале"))  # fmt: skip
        finally:
            self._tasks.pop(film_id, None)
            self._waits_chat.discard(film_id)  # a wait a failure ended without its word

    @one_at_a_time
    async def edit_scene(self, film_id: str, n: int, spec: dict[str, Any]) -> dict[str, Any]:
        """A scene changed by hand (50.8) - only what `spec` names: words, prompt, mode, seconds, seed (none or below
        0 - a new one each time it is filmed), sound_words (52.6: what is heard), say (53.3: the narrator's line),
        speaks (57.4: the person in the frame says it). What the video model is given has changed - a clip filmed is
        of the
        scene as it was: the scene is stale, the filmed ones that go on from it too, the joined file forgotten, and
        what the look said of it (51.1) is of another scene. The words alone change nothing else; another line of
        the narrator's - the joined file alone is forgotten: the clip stays."""
        found = await self._film(film_id)
        scene = next((s for s in found["scenes"] if s["n"] == n), None)
        if scene is None:
            raise DirectorError(tr("нет такой сцены"), 404)
        fields: dict[str, Any] = {}
        if spec.get("words") is not None:
            fields["words"] = _within(spec["words"], TEXT_CHARS["words"])
        if spec.get("prompt") is not None:
            fields["prompt"] = _within(spec["prompt"], TEXT_CHARS["prompt"])
            if not fields["prompt"]:
                raise DirectorError(tr("нужно описание сцены для модели видео"), 422)
        if spec.get("mode") is not None or spec.get("seconds") is not None:
            model = await self.video_model(found)
            if (mode := spec.get("mode")) is not None:
                if n == 1 and mode in ("continue", "frames"):
                    raise DirectorError(tr("первой сцене продолжать нечего — выберите другой режим"), 422)
                if mode not in scene_modes(model["modes"], bool(found["photo"])):
                    raise DirectorError(tr("так сцена начаться не может: у фильма нет фото товара или модель видео "
                                           "так не снимает"), 422)  # fmt: skip
                fields["mode"] = mode
            if spec.get("seconds") is not None:
                least, most = (await self._limits()).scene_s
                length = min(most, max(least, float(spec["seconds"])))
                fields["frames"] = frames_for(length, int(model["clip"]["fps"]), int(model["clip"]["step"]))
        if "seed" in spec:
            fields["seed"] = None if spec["seed"] is None or int(spec["seed"]) < 0 else int(spec["seed"])
        if spec.get("sound_words") is not None:
            fields["sound_words"] = _within(spec["sound_words"], visual.SOUND_WORDS)
        if spec.get("say") is not None:
            fields["say"] = _within(spec["say"], TEXT_CHARS["say"])
        if spec.get("speaks") is not None:
            fields["speaks"] = int(bool(spec["speaks"]))
        other = any(fields[k] != scene[k] for k in ("prompt", "mode", "frames", "seed", "sound_words") if k in fields)
        spoken = ("say" in fields and fields["say"] != scene["say"]) or (
            "speaks" in fields and bool(fields["speaks"]) != scene["speaks"])  # fmt: skip
        if "say" in fields and fields["say"] != scene["say"]:
            fields["says"] = ""  # (64.11) its lines in other languages are of the line it had
        if "prompt" in fields and fields["prompt"] != scene["prompt"]:
            fields["edited"] = 1  # (63.1б) the person's own words: the look does not rewrite them by itself
        if other:
            # (63.1а) its takes are of the scene as it was - and (63.1б) what the look proposed for it
            fields |= UNLOOKED | {"proposed": ""}
        if "sound_words" in fields and fields["sound_words"] != scene["sound_words"]:
            fields["heard"] = ""  # (53.13) what was heard is of the sound asked before
        if other and scene["status"] != "new":
            fields |= {"status": "stale" if scene["job_id"] and scene["status"] != "failed" else "new", "error": ""}

        def write(conn: sqlite3.Connection) -> None:
            if other:
                row = conn.execute("SELECT takes, job_id FROM film_scenes WHERE film_id = ? AND n = ?",
                                   (film_id, n)).fetchone()  # fmt: skip
                fields["takes"] = outdated(*row)
            if fields:
                update_scene(conn, film_id, n, **fields)
            if other:
                _stale_after(conn, film_id, n)
            if other or spoken:
                update_film(conn, film_id, file="")

        await self._db.acall(write)
        return await self._changed(film_id)

    @one_at_a_time
    async def choose_take(self, film_id: str, n: int, job_id: str) -> dict[str, Any]:
        """(63.1а) Another of the scene's takes is the scene's clip - the person's choice: the prompt and the guidance
        it was filmed from and the look's words on it with it. The filmed scenes that go on from the scene are stale
        (one that went on from this very take is the scene's again), the joined film forgotten. Not a take of this
        scene, or its clip is no more - refused."""
        found = await self._film(film_id)
        scene = next((s for s in found["scenes"] if s["n"] == n), None)
        take = next((t for t in scene["takes"] if t["job"] == job_id), None) if scene is not None else None
        job = await self._db.acall(lambda conn: visual.job(conn, job_id)) if take is not None else None
        if job is None or self._studio.file(job) is None:
            raise DirectorError(tr("нет такого дубля у этой сцены"), 404)
        if take["now"] and scene["status"] == "done":
            return self.shown(found)

        def write(conn: sqlite3.Connection) -> None:
            # (63.1б) what the look proposed was for the description the scene had
            proposed = scene["proposed"] if take["prompt"] == scene["prompt"] else ""
            update_scene(conn, film_id, n, job_id=job_id, status="done", error="", prompt=take["prompt"],
                         cfg=take.get("cfg"), verdict=take.get("verdict") or "", reason=take.get("reason") or "",
                         before="", edited=int(bool(take.get("edited"))), proposed=proposed)  # fmt: skip
            _stale_or_back(conn, film_id, n)
            update_film(conn, film_id, file="")

        await self._db.acall(write)
        return await self._changed(film_id)

    @one_at_a_time
    async def rewrite_scene(self, film_id: str, n: int, wish: str, *,
                            timeout_s: float | None = None) -> dict[str, Any]:  # fmt: skip
        """(63.1д) A scene written anew by the person's wish, said in their own language: the director's model - the
        film's, else the role's - gets the idea, the scene as it is and the wish, and answers with the scene's
        description and what happens in it. They are the scene's as after a change by hand (`edit_scene`): the scene
        is stale, the look does not rewrite its description. The film as it begins («режиссёр переписывает сцену
        N»); the question goes on in the background, «Стоп» lets it go, what did not come out is the film's error."""
        found = await self._film(film_id)
        scene = next((s for s in found["scenes"] if s["n"] == n), None)
        if scene is None:
            raise DirectorError(tr("нет такой сцены"), 404)
        wish = " ".join(str(wish).split())
        if not wish:
            raise DirectorError(tr("напишите, что изменить в сцене"), 422)
        if len(wish) > WISH_CHARS:
            raise DirectorError(tr("слишком длинно: не больше {count} знаков", count=WISH_CHARS), 422)
        chosen = found["director"] or await self._db.acall(role_model)
        if not chosen:
            raise DirectorError(tr("выберите модель для роли «Режиссёр»: «Модели» → «Роли»"), 422)
        model = await self.video_model(found)
        seconds = (scene["frames"] - 1) / int(model["clip"]["fps"])
        # (64.0г) a scene that has its full prompt keeps it full; one that still waits for its first frame is written
        # anew in short, and its full prompt is written from that - the person's wish in it - before it is filmed
        full = film_prompts.recipe(model).words(scene["mode"])
        told = bool(scene["told_from"]) or scene["mode"] == "text"
        waits = full is not None and not told and not scene["edited"] and bool(scene["brief"])
        system, prompt, form = rewrite_question(found["idea"], scene, seconds, wish, full if told else None)
        stop = self._stops[film_id] = asyncio.Event()
        began = await self._changed(film_id, status="writing", error="", checking=n)

        async def ask() -> None:
            got, error = None, ""
            try:
                got = await self._judge.complete(
                    chosen, system, prompt, rewrite_reader(scene), conversation_id=None,
                    meta={"purpose": "director", "film_id": film_id, "scene": n}, form=form,
                    timeout_s=WRITE_TIMEOUT_S if timeout_s is None else timeout_s, cancel=stop)  # fmt: skip
            except JudgeError as exc:
                error = "" if stop.is_set() else tr("сцена {n} не переписана: {error}", n=n, error=exc)
                got = {"tokens": exc.tokens, "cost_usd": exc.cost_usd}
            finally:
                self._stops.pop(film_id, None)
            # the film at rest and the scene changed are one step: no other change of the film slips in between
            async with self._locks.setdefault(film_id, asyncio.Lock()):
                await self._db.acall(lambda conn: conn.execute(
                    "UPDATE films SET tokens = tokens + ?, cost_usd = round(cost_usd + ?, 6) WHERE id = ?",
                    (got["tokens"], got["cost_usd"], film_id)))  # fmt: skip
                await self._changed(film_id, status="ready", error=error, checking=0)
                if "prompt" in got:
                    await Director.edit_scene.__wrapped__(self, film_id, n, {"prompt": got["prompt"],
                                                                              "words": got["words"]})  # fmt: skip
                    if waits:
                        await self._scene(film_id, n, brief=got["prompt"], edited=0)

        self._tasks[film_id] = asyncio.create_task(self._background(film_id, ask()))
        return began

    @one_at_a_time
    async def look_at(self, film_id: str, n: int) -> dict[str, Any]:
        """(63.1в) «Проверить сцену»: the director's model looks at the scene's take as it lies - whether it stays,
        its mark, why not - and nothing is filmed anew: what the look would film by is the scene's `proposed`. The
        film as it begins («режиссёр смотрит сцену N»); the look goes on in the background, «Стоп» ends it. A scene
        not filmed, no model for the role - refused. It is asked for by the person: the film's own switch may be
        off."""
        found = await self._film(film_id)
        scene = next((s for s in found["scenes"] if s["n"] == n), None)
        if scene is None:
            raise DirectorError(tr("нет такой сцены"), 404)
        job = await self._db.acall(lambda conn: visual.job(conn, scene["job_id"])) if scene["job_id"] else None
        if scene["status"] != "done" or job is None or self._studio.file(job) is None:
            raise DirectorError(tr("сцена {n} не снята — смотреть нечего", n=n), 422)
        if not (found["director"] or await self._db.acall(role_model)):
            raise DirectorError(tr("выберите модель для роли «Режиссёр»: «Модели» → «Роли»"), 422)
        model = await self.video_model(found)
        stop = self._stops[film_id] = asyncio.Event()
        began = await self._changed(film_id, status="filming", error="", checking=n)
        self._tasks[film_id] = asyncio.create_task(self._looked(found, model, n, job, stop))
        return began

    async def _looked(self, found: dict[str, Any], model: dict[str, Any], n: int, job: dict[str, Any],
                      stop: asyncio.Event) -> None:  # fmt: skip
        """(63.1в) One look at a filmed scene, and the film at rest again: what did not come out is its `error`."""
        film_id, error = found["id"], ""
        looks = {"left": 0, "all": 0, "spent": 0.0, "off": "", "on": True, "missing": 0, "missed": [], "why": "",
                 "only": True, "kept": False}  # fmt: skip
        try:
            await self._look(found, model, n, job, looks, stop)
            error = "" if stop.is_set() else looks["off"] or unlooked(looks["missed"], looks["why"])
        except Exception:
            log.exception("film %s", film_id)
            error = tr("внутренняя ошибка хаба — подробности в журнале")
        finally:
            self._stops.pop(film_id, None)
            self._tasks.pop(film_id, None)
            await self._changed(film_id, status="ready", error=error, checking=0)

    @one_at_a_time
    async def shoot(self, film_id: str, *, only: int | None = None, proposed: bool = False) -> dict[str, Any]:
        """«Снять всё» and «Продолжить» (50.7): the scenes not filmed - new, failed, stale - go one after another, in
        order; `only` - «Переснять»: that scene alone. The film as it begins; it goes on in the background.
        (63.1б) `proposed`, with `only` - «Переснять по описанию режиссёра»: the scene is filmed by the description
        the look proposed for it, which is the scene's own from now on - and the look's to change again."""
        found = await self._film(film_id)
        model = await self.video_model(found)
        limits = await self._limits(scenes=found["scenes"], fps=float(found["fps"] or model["clip"]["fps"]))
        if limits == CHIP and model["vae_cpu"]:  # (M3.1) half an hour a scene
            raise DirectorError(tr(MAC_FILM_WORDS))
        scenes = [s for s in found["scenes"] if (s["n"] == only if only else s["status"] != "done")]
        if not scenes:
            words = (tr("нет такой сцены") if only else tr("снимать нечего: все сцены сняты") if found["scenes"]
                     else tr("сначала соберите сценарий"))  # fmt: skip
            raise DirectorError(words, 422)
        # (64.1) «Авто»'s model is here no more, and another one would film the rest: one film is filmed by one model -
        # with scenes filmed already that is the person's to say
        gone = took(found, "video") if not found["model_id"] else ""
        if gone and gone != model["model_id"]:
            if any(s["status"] == "done" for s in found["scenes"]):
                raise DirectorError(tr("модели видео, которая снимала эти сцены, на компьютере больше нет — выберите "
                                       "другую: «Модели фильма…»"), 422)  # fmt: skip
            numbers = {s["n"] for s in scenes}

            def refit(conn: sqlite3.Connection) -> dict[str, Any]:
                for scene in found["scenes"]:
                    update_scene(conn, film_id, scene["n"],
                                 **refitted(scene, found, bool(found["photo"]), None, model))  # fmt: skip
                update_film(conn, film_id, fps=int(model["clip"]["fps"]))
                return film(conn, film_id)

            found = await self._db.acall(refit)
            scenes = [s for s in found["scenes"] if s["n"] in numbers]
        if proposed:
            if not only or not scenes[0]["proposed"]:
                raise DirectorError(tr("режиссёр ничего не предлагал для этой сцены"), 422)
            await self._db.acall(lambda conn: update_scene(
                conn, film_id, only, prompt=scenes[0]["proposed"], edited=0, proposed="", cfg=None,
                told_from=self._told_from(found, scenes[0])))  # (64.0) and is not described anew  # fmt: skip
        self._stops[film_id] = asyncio.Event()
        began = await self._changed(film_id, status="filming", error="",
                                    chosen=self._keeps(found, {"video": model["model_id"]}))  # fmt: skip
        self._tasks[film_id] = asyncio.create_task(self._shoot(found, model, [s["n"] for s in scenes]))
        return began

    async def _looker(self, found: dict[str, Any]) -> str:
        """(64.5) Who looks at the film's scenes as they are filmed: the director's model; '' - nobody."""
        return (found["director"] or await self._db.acall(role_model) or "") if found["checks"] else ""

    async def wait(self, film_id: str) -> dict[str, Any]:
        """(64.5; DirectorIssues, recommendation Т33) How long «Снять всё» and «Собрать ролик» are going to take as the
        film stands, by what they took on this computer before - {shoot: [with no scene filmed anew, with as many as
        the look may ask for], join}, seconds; None - it was not measured here yet, or what would do it is not here."""
        found = await self._db.acall(lambda conn: film(conn, film_id))
        if found is None:
            raise DirectorError(tr("нет такого фильма"), 404)
        return {"shoot": await self._shoot_wait(found), "join": await self._join_wait(found)}

    async def _shoot_wait(self, found: dict[str, Any]) -> list[float] | None:
        scenes = [s for s in found["scenes"] if s["status"] != "done"]
        try:
            model = await self.video_model(found)
        except DirectorError:
            return None
        who = await self._looker(found)

        def read(conn: sqlite3.Connection) -> tuple[float | None, float]:
            pace = film_models.history(conn).get(model["model_id"], {}).get("pace")
            return pace, paces.usual(conn, f"shoot:{who}")

        pace, beside = await self._db.acall(read)
        # (64.9, the live film) a director that looks and was never timed at it here was left out of the sum: 265-530 s
        # were promised, and the shooting took 835
        if not scenes or pace is None or (who and beside is None):
            return None
        width, height = video_size(found["shape"], False, model["clip"])
        seconds = sum(s["frames"] - 1 for s in scenes) / int(model["clip"]["fps"])
        least = seconds * width * height / 1e6 * pace + (beside or 0.0) * len(scenes)
        again = max(RETAKES, len(scenes)) if who and found["retakes"] else 0  # as many as a shooting allows (`_shoot`)
        return [round(least, 1), round(least * (1 + again / len(scenes)), 1)]

    async def _join_wait(self, found: dict[str, Any]) -> list[float] | None:
        """The pieces of the added sound not made yet, each by its model's usual time, and what a joining takes besides.
        (64.9, the live film) [with each scene's sound right at once, with each made FX_TAKES times]: counted once
        alone, 147 s were promised of a joining that took 222. A scene filmed with a sound the listener called wrong
        is to have one made; one not heard yet may be."""
        if not found["scenes"]:
            return None
        film_id, todo, seconds = found["id"], [], 0.0
        models = {part: await self._makes(found, part) for part in SOUNDS}
        if found["bed_words"] or found["music"] == "made":
            try:
                seconds = await self._length(found)
            except DirectorError:
                return None

        def missing() -> list[str]:
            tempo, tongue = float(found.get("voice_tempo") or 1.0), tongue_of(found)
            for s in found["scenes"] if found["voice"] else ():
                key = line_key(found["voice"], s["say"], int(s.get("say_take") or 0), tempo, models["voice"],
                               found["voice_tone"], tongue)  # fmt: skip
                if s["say"] and not self._piece(film_id, "say", *key).is_file():
                    todo.append(models["voice"])
            if found["music"] == "made" and found["music_words"]:
                key = (*music_key(found["music_words"], seconds), *made_by("music", models["music"]))
                if not self._piece(film_id, "music", *key).is_file():
                    todo.append(models["music"])
            if found["bed_words"]:
                key = (found["bed_words"], round(seconds), *made_by("effects", models["effects"]))
                if not self._piece(film_id, "bed", *key).is_file():
                    todo.append(models["effects"])
            for s in found["scenes"] if found["sound"] and models["effects"] else ():
                # a clip joined without its first frame, the scene before's last (63.1л), is that much shorter
                lengths = [(job["frames"] - cut) / job["fps"] for cut in (0, 1)] if (job := silent.get(s["n"])) else []
                if s["sound_words"] and lengths and not any(
                        self._piece(film_id, "fx", *sound_key(s, long, models["effects"])).is_file()
                        for long in lengths):  # fmt: skip
                    todo.append(models["effects"])
                    scenes.append(s["n"])
            return todo

        def read(conn: sqlite3.Connection) -> tuple[dict[int, dict[str, Any]], dict[str, float | None]]:
            jobs = {s["n"]: visual.job(conn, s["job_id"]) if s["job_id"] else None for s in found["scenes"]}
            own = {s["n"]: s["heard"].get("own") or {} for s in found["scenes"]}
            wrong = {n: job for n, job in jobs.items() if job is not None and (
                not job.get("sound") or (own[n].get("job") == job["id"] and own[n].get("bad")))}  # fmt: skip
            unheard.extend(
                n for n, job in jobs.items() if job is not None and job.get("sound") and own[n].get("job") != job["id"]
            )
            kinds = [f"sound:{m}" for m in models.values()] + ["join", "join+heard", "join+lips"]
            return wrong, {kind: paces.usual(conn, kind) for kind in kinds}

        unheard: list[int] = []  # filmed with sound, and not heard yet
        scenes: list[int] = []  # whose sound is to be made
        silent, usual = await self._db.acall(read)
        speaks = found["voice"] and any(s["speaks"] and s["say"] for s in found["scenes"])
        pieces = await asyncio.to_thread(missing)
        listens = found["sound"] and models["effects"] and await self._sound.ready("listener")
        doubt = sum(s["n"] in unheard and bool(s["sound_words"]) for s in found["scenes"])
        again = len(scenes) * (FX_TAKES - 1) + doubt * FX_TAKES if listens else 0
        more = [usual[f"sound:{models['effects']}"]] * again
        took = [usual["join+lips" if speaks else "join+heard" if again else "join"],
                *(usual[f"sound:{m}"] for m in pieces)]  # fmt: skip
        return None if None in took + more else [round(sum(took), 1), round(sum(took + more), 1)]

    async def stop(self, film_id: str) -> dict[str, Any]:
        """«Стоп»: the director's question is let go, or the scene being filmed is stopped in the engine and no next
        one begins; the film as it is once it has stopped. A film being joined is stopped too: its added sound's
        making (53.3) - the engine of sound killed, the pieces made stay - and ffmpeg, which joins every frame as a
        key frame and takes minutes for a long film («мелочи» С8: «это недолго» was said of a film with nothing
        added, and its «Стоп» refused)."""
        found = await self._db.acall(lambda conn: film(conn, film_id))
        if found is None:
            raise DirectorError(tr("нет такого фильма"), 404)
        if found["status"] == "joining" and film_id not in self._stops:
            raise DirectorError(tr("ролик склеивается — это недолго, дождитесь конца"))
        if (stop := self._stops.get(film_id)) is not None:
            stop.set()
        if (task := self._tasks.get(film_id)) is not None:
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task
        return await self._db.acall(lambda conn: film(conn, film_id))

    async def _spec(self, found: dict[str, Any], model: dict[str, Any], scene: dict[str, Any]) -> dict[str, Any]:
        """A scene as the Studio's video: its first frame by its mode - the product's photo, the last frame of the
        scene before (that scene's job: `Visual.source` takes its end) - and, «к фото», the photo as its last."""
        fps = int(model["clip"]["fps"])
        spec = {"prompt": scene["prompt"], "model": model["model_id"], "shape": found["shape"], "shape_fixed": True,
                "seconds": (scene["frames"] - 1) / fps, "seed": scene["seed"]}  # fmt: skip
        if scene.get("cfg"):  # (51.3) the guidance the look asked for
            spec["cfg"] = scene["cfg"]
        # (52.6) the film's switch and what is heard in the scene; a model that films no sound takes neither
        spec |= {"sound": bool(found["sound"]), "sound_words": scene.get("sound_words") or ""}
        if scene["mode"] in ("picture", "frames"):
            photo = (await self._photo(found) or [{}])[0].get("data")
            if not photo:
                raise DirectorError(tr("у фильма нет фото товара — добавьте его или смените режим сцены"), 422)
            spec["last_png" if scene["mode"] == "frames" else "from_png"] = photo
        if scene["mode"] in ("continue", "frames"):
            before = await self._db.acall(lambda conn: conn.execute(
                "SELECT job_id, status FROM film_scenes WHERE film_id = ? AND n = ?", (found["id"], scene["n"] - 1),
            ).fetchone())  # fmt: skip
            if before is None or before["status"] != "done" or not before["job_id"]:
                raise DirectorError(tr("сцена {n} продолжает сцену {before}, а та не снята — сначала снимите её",
                                       n=scene["n"], before=scene["n"] - 1), 422)  # fmt: skip
            spec["from_job"] = before["job_id"]
        return spec

    async def _scene(self, film_id: str, n: int, **fields: Any) -> None:
        await self._db.acall(lambda conn: update_scene(conn, film_id, n, **fields))
        await self._changed(film_id)

    async def _the_scene(self, film_id: str, n: int) -> dict[str, Any]:
        return next(s for s in (await self._db.acall(lambda conn: film(conn, film_id)))["scenes"] if s["n"] == n)

    def _keep_card(self, stop: asyncio.Event) -> None:
        """The card stays the Studio's between the film's scenes; taken from the film meanwhile - the film stops."""
        self._studio.keep(stop.set, tr(FILM_WORDS))

    async def _take(self, found: dict[str, Any], model: dict[str, Any], n: int, stop: asyncio.Event,
                    looked: dict[str, Any] | None = None) -> tuple[dict[str, Any] | None, str]:  # fmt: skip
        """One take of scene `n`: (its job done, '') - or (None, why the film stops at this scene; '' - «Стоп»).
        (The Studio's audit, Б3) A scene filmed before keeps that take when the new one does not come out - refused,
        failed, stopped: «Переснять» took the clip away for an attempt, and a film that was whole could not be joined
        until the scene was filmed once more, though the clip lay on the disk. The joined film stays with it.
        `looked` - what the look said of the take before (the shooting forgets it before its first take): back
        with it."""
        film_id = found["id"]

        def kept(conn: sqlite3.Connection) -> tuple[dict[str, Any], str, dict[str, Any] | None]:
            scene = dict(conn.execute("SELECT status, job_id, heard FROM film_scenes WHERE film_id = ? AND n = ?",
                                      (film_id, n)).fetchone())  # fmt: skip
            joined = conn.execute("SELECT file FROM films WHERE id = ?", (film_id,)).fetchone()[0]
            filmed = scene["status"] in ("done", "stale") and scene["job_id"]
            return scene, joined, visual.job(conn, scene["job_id"]) if filmed else None

        before, joined, clip = await self._db.acall(kept)

        async def back() -> bool:
            """The take before is the scene's again - if there was one and its clip is here."""
            if clip is None or self._studio.file(clip) is None:
                return False
            fields = {**before, "error": "", **(looked or {}), "before": ""}
            film_file = joined if self.own(joined) is not None else ""

            def write(conn: sqlite3.Connection) -> None:
                update_scene(conn, film_id, n, **fields)
                update_film(conn, film_id, file=film_file)

            await self._db.acall(write)
            await self._changed(film_id)
            return True

        scene, spec = await self._the_scene(film_id, n), {}
        try:
            spec = await self._spec(found, model, scene)
            job = await self._studio.video(spec, "film")
        except (DirectorError, visual.VisualError) as exc:
            if not await back():
                await self._scene(film_id, n, status="failed", error=str(exc))
            return None, tr("сцена {n} не снята: {error}", n=n, error=exc)
        # (63.1а) the take as the scene keeps it once it is filmed: what it was filmed from, what it goes on from
        take = {"job": job["id"], "score": None, "verdict": "", "reason": "", "prompt": scene["prompt"],
                "cfg": scene.get("cfg"), "from": spec.get("from_job"), "edited": scene["edited"]}  # fmt: skip
        await self._db.acall(lambda conn: update_film(conn, film_id, file=""))  # the joined film is of the old
        # («мелочи» С9) the take before is kept in the scene's row too, not in memory alone: the cleanup of old
        # pictures leaves its clip, and a hub that dies meanwhile gives it back when it starts (`start`)
        kept_before = json.dumps({**before, **(looked or {})}, ensure_ascii=False) if clip is not None else ""
        await self._scene(film_id, n, status="filming", error="", job_id=job["id"], heard="", before=kept_before)
        await self._bus.publish("film.progress", {"id": film_id, "scene": n, "job": job["id"]}, persist=False)
        done = await self._studio.until_done(job["id"], stop)
        if done is not None and done["status"] == "done":

            def filmed(conn: sqlite3.Connection) -> set[str]:
                _stale_after(conn, film_id, n)
                row = conn.execute("SELECT takes FROM film_scenes WHERE film_id = ? AND n = ?", (film_id, n)).fetchone()
                # the oldest go first; the newest is the scene's own now
                stay = [*takes_of(row[0]), take][-TAKES:]
                update_scene(conn, film_id, n, status="done", before="", takes=json.dumps(stay, ensure_ascii=False))
                return {t["job"] for t in takes_of(row[0], old=True)} - {t["job"] for t in stay}

            await self._forget(await self._db.acall(filmed))
            await self._changed(film_id)
            return done, ""
        if stop.is_set():
            if not await back():
                await self._scene(film_id, n, status="new", error="", before="")
            return None, ""
        said = (done or {}).get("error") or tr("видео не снято")
        if not await back():
            await self._scene(film_id, n, status="failed", error=said, before="")
        return None, tr("сцена {n} не снята: {error}", n=n, error=said)

    @staticmethod
    def _tells() -> dict[str, Any]:
        """(64.0) The descriptions of one storyboard, or of one shooting: the scenes that were left without (`missed`)
        and why, how many in a row (`missing`), what the answers cost (`spent`)."""
        return {"missed": [], "why": "", "missing": 0, "spent": 0.0}

    @staticmethod
    def _told_from(found: dict[str, Any], scene: dict[str, Any]) -> str:
        """(64.0) What a scene's full description is written from, as its row keeps it: the pictures it begins and
        ends on and how the film looks; '' - there is no such picture (yet): the scene before is not filmed, the
        film has no photo."""
        frames = []
        if scene["mode"] in ("continue", "frames"):
            before = next((s for s in found["scenes"] if s["n"] == scene["n"] - 1), None)
            if before is None or before["status"] != "done" or not before["job_id"]:
                return ""
            frames.append(before["job_id"])
        if scene["mode"] in ("picture", "frames"):
            if not found["photo"]:
                return ""
            frames.append(f"{found['photo']}@{found['shape']}")  # cropped to the film's shape
        looks = hashlib.sha256(found["appearance"].encode()).hexdigest()[:8] if found["appearance"] else ""
        return "|".join([scene["mode"], *frames, looks])

    async def _ends_on(self, found: dict[str, Any], model: dict[str, Any],
                       scene: dict[str, Any]) -> list[dict[str, str]]:  # fmt: skip
        """(64.0) The pictures a scene begins and ends on, as a question's: the last frame of the scene before, the
        product's photo as it is filmed - in that order (`film_prompts.PICTURES`)."""
        images = []
        if scene["mode"] in ("continue", "frames"):
            before = next(s for s in found["scenes"] if s["n"] == scene["n"] - 1)
            frame = await self._studio.source({"from_job": before["job_id"]})
            images.append({"media_type": "image/png", "data": base64.b64encode(frame).decode("ascii")})
        return images + (await self._framed(found, model, fetch=True) if scene["mode"] in ("picture", "frames")
                         else [])  # fmt: skip

    async def _describe(self, film_id: str, model: dict[str, Any], n: int, tells: dict[str, Any],
                        stop: asyncio.Event, *, kept: bool = False) -> None:  # fmt: skip
        """(64.0; DirectorIssues, problem 265) Scene `n`'s full prompt, written by the director's model as the video
        model wants it (`film_prompts.recipe`) with the scene's first frame before its eyes. Not written: for a model
        the storyboard's short prompt is right for; over the person's own words (`edited`); for a film written before
        (no `brief`); again from the same frame - a prompt the look has mended stays. What does not come out leaves
        the scene the prompt it has, and `tells` says so; DESCRIBE_MISSES such in a row - the rest are not asked for.
        `kept` - the film is being shot and keeps the card: a director on this computer answers from it."""
        found = await self._db.acall(lambda conn: film(conn, film_id))
        scene = next(s for s in found["scenes"] if s["n"] == n)
        room = film_prompts.recipe(model).words(scene["mode"])
        if room is None or scene["edited"] or not scene["brief"] or stop.is_set():
            return
        told_from = self._told_from(found, scene)
        if not told_from or told_from == scene["told_from"] or tells["missing"] >= DESCRIBE_MISSES:
            return
        chosen = found["director"] or await self._db.acall(role_model)
        if not chosen:
            return
        local = self._judge.local(chosen)
        seconds = round((scene["frames"] - 1) / int(model["clip"]["fps"]), 1)
        system, prompt, form = film_prompts.question(found, scene, seconds, room, BEGINS[scene["mode"]])
        self._telling[film_id] = n
        await self._changed(film_id)
        try:
            images = await self._ends_on(found, model, scene)
            if local and kept:  # its answer comes from the card: the film lets it go for the question (51.3)
                self._studio.lend(stop.set)
            shorter = {"effort": LOOK_EFFORT, "max_tokens": LOOK_TOKENS} if local else {}  # (М4) as the look is asked
            try:
                said = await self._judge.complete(chosen, system, prompt,
                                                  film_prompts.reader(room, TEXT_CHARS["prompt"]), conversation_id=None,
                                                  meta={"purpose": "director", "film_id": film_id, "scene": n},
                                                  form=form, images=images or None, timeout_s=DESCRIBE_TIMEOUT_S,
                                                  cancel=stop, **shorter)  # fmt: skip
            finally:
                if local and kept:
                    self._keep_card(stop)
        except (JudgeError, DirectorError, visual.VisualError) as exc:
            await self._paid(film_id, tells, getattr(exc, "tokens", 0), getattr(exc, "cost_usd", 0.0))
            if not stop.is_set():
                tells["missing"] += 1
                tells["missed"].append(n)
                tells["why"] = str(exc)
            return
        finally:
            self._telling.pop(film_id, None)
            await self._changed(film_id)
        tells["missing"] = 0
        await self._paid(film_id, tells, said["tokens"], said["cost_usd"])
        await self._scene(film_id, n, prompt=said["prompt"], told_from=told_from)

    async def _count(self, film_id: str, looks: dict[str, Any], chosen: str, ends: list[dict[str, str]],
                     ask: dict[str, Any]) -> dict[str, str] | None:  # fmt: skip
        """(64.9) The parts of a take counted in its first and last frames (`ends`) by a model not told of the scene;
        None - they are as many, or its answer was no count: the look goes on without it."""
        system, prompt, form = count_question()
        try:
            said = await self._judge.complete(chosen, system, prompt, count_reader, form=form, images=ends, **ask)
        except JudgeError as exc:
            if exc.kind != "form" or ask["cancel"].is_set():  # silent, or not there: the look would hear no more
                raise
            await self._paid(film_id, looks, exc.tokens, exc.cost_usd)
            log.info("a take's parts are not counted: %s", exc)
            return None
        await self._paid(film_id, looks, said["tokens"], said["cost_usd"])
        return {key: said[key] for key in ("first", "last", "changed")} if said["changed"] else None

    async def _look(self, found: dict[str, Any], model: dict[str, Any], n: int, job: dict[str, Any],
                    looks: dict[str, Any], stop: asyncio.Event) -> bool:  # fmt: skip
        """The take of scene `n` looked at by the director's model (51.3): three of its frames and the product's
        photo. Whether the scene is filmed anew - it is not good, and the scene's and the shooting's retakes are not
        used up: then its prompt (and guidance) are the look's. `looks` - the shooting's: `left` retakes, `spent`
        dollars, `off` - why no scene is looked at from now on (a look that does not come out stops none: the scene
        stays filmed). (М4) A director on this computer thinks less and within LOOK_TOKENS; a look the model said
        nothing of in time, or not in the form asked (an answer that length cut off too), leaves this one scene not
        looked at - `missed`, `why` - and the next one is looked at; LOOK_MISSES such in a row (`missing`) - none
        after them."""
        # (63.1в, 63.1г) `only` - a look that films nothing anew: «Проверить сцену», a film whose look only marks;
        # `kept` - the film keeps the card meanwhile: it is being shot
        film_id, only, kept = found["id"], bool(looks.get("only")), bool(looks.get("kept", True))
        if looks["off"] or stop.is_set():
            return False
        chosen = found["director"] or await self._db.acall(role_model)
        if not chosen:
            looks["off"] = tr("сцены не проверены: выберите модель для роли «Режиссёр»")
            return False
        if looks["spent"] >= LOOK_USD:
            looks["off"] = tr("проверка сцен остановлена: её расход дошёл до ${usd}", usd=f"{LOOK_USD:g}")
            return False
        scene = await self._the_scene(film_id, n)
        room, local = cfg_room(model, scene), self._judge.local(chosen)
        await self._changed(film_id, checking=n)
        try:
            frames = await self._studio.look(job, LOOK_FRAMES, LOOK_SIDE)
            photo = await self._photo(found)
            images = [{"media_type": "image/jpeg", "data": base64.b64encode(f).decode("ascii")} for f in frames]
            full = film_prompts.recipe(model).words(scene["mode"])  # (64.0г) as full as the video model wants it
            after = next((s for s in found["scenes"] if s["n"] == n + 1), None)
            if local and kept:  # its answer comes from the card: the film lets it go for the question
                self._studio.lend(stop.set)
            # (63.1в) a look alone keeps no card: «Выгрузить» while its director here answers stops it, as a film
            # being joined (`_fits`, С3)
            asking = self._studio.asking(stop.set) if local and not kept else contextlib.nullcontext()
            shorter = {"effort": LOOK_EFFORT, "max_tokens": LOOK_TOKENS} if local else {}  # (М4) a cloud's: as was
            ask = {"conversation_id": None, "meta": {"purpose": "director", "film_id": film_id, "scene": n},
                   "timeout_s": LOOK_TIMEOUT_S, "cancel": stop, **shorter}  # fmt: skip
            try:
                with asking:
                    counted = await self._count(film_id, looks, chosen, [images[0], images[-1]], ask)
                    system, prompt, form = look_question(
                        scene | ({"tries": 0} if only else {}),  # «Проверить сцену»: the take it has, none before it
                        photo=bool(photo), cfg=room, frames=len(frames), room=full, counted=counted,
                        goes_on=after is not None and after["mode"] in ("continue", "frames"))  # fmt: skip
                    said = await self._judge.complete(chosen, system, prompt, look_reader(room), form=form,
                                                      images=images + photo, **ask)  # fmt: skip
            finally:
                if local and kept:
                    self._keep_card(stop)
        except (JudgeError, DirectorError, visual.VisualError) as exc:
            # (М4) the answers not in the form asked were paid for (ВО13): the film's, and within the looks' LOOK_USD
            await self._paid(film_id, looks, getattr(exc, "tokens", 0), getattr(exc, "cost_usd", 0.0))
            if stop.is_set():
                return False
            # a take filmed anew after a look: what that look said was of the take before
            if scene["verdict"] and not only:
                await self._scene(film_id, n, verdict="", reason="")
            looks["missing"] += 1
            if getattr(exc, "kind", "") in ("timeout", "form") and looks["missing"] < LOOK_MISSES:
                looks["missed"].append(n)  # this scene not looked at, the next one is (М4)
                looks["why"] = str(exc)
            else:
                looks["off"] = tr("сцены не проверены: {error}", error=exc)
            return False
        finally:
            await self._changed(film_id, checking=0)
        looks["missing"] = 0
        await self._paid(film_id, looks, said["tokens"], said["cost_usd"])
        # (63.1а) what the look said of this take stays with the take: the best of a scene's takes is kept (`_best`)
        marked = {"score": said["score"], "verdict": "ok" if said["ok"] else "reject", "reason": said["reason"]}
        await self._db.acall(lambda conn: self._mark(conn, film_id, n, job["id"], marked))
        if said["ok"]:
            await self._scene(film_id, n, verdict="ok", reason="", proposed="")
            return False
        fields: dict[str, Any] = {"verdict": "reject", "reason": said["reason"]}
        # (63.1б; DirectorIssues, problem 8) a description the person wrote by hand is theirs: the look's own is kept
        # beside it (`proposed`), and the scene is filmed by it only when the person says so (`shoot`)
        # (63.1в) nor is anything filmed anew after «Проверить сцену»: what the look would film by is proposed
        held = (only or scene["edited"]) and bool(said["prompt"])
        again = not only and not held and scene["tries"] < RETAKES and looks["left"] > 0
        if held:
            fields["proposed"] = said["prompt"]
        elif only:
            fields["proposed"] = ""
        elif again:
            looks["left"] -= 1
            fields["tries"] = scene["tries"] + 1
            if said["prompt"]:
                fields["prompt"] = said["prompt"]
            if said["cfg"] is not None:
                fields["cfg"] = said["cfg"]
            if not said["prompt"] and said["cfg"] is None:  # nothing else to film it by: another seed
                fields["seed"] = None
        elif scene["tries"] < RETAKES:
            looks["off"] = tr("проверка сцен остановлена: пересъёмок за эту съёмку уже {count}", count=looks["all"])
        await self._scene(film_id, n, **fields)
        return again

    @staticmethod
    def _mark(conn: sqlite3.Connection, film_id: str, n: int, job_id: str, said: dict[str, Any]) -> None:
        """(63.1а) What the look said of a take - its mark, the verdict, the reason - written to that take."""
        row = conn.execute("SELECT takes FROM film_scenes WHERE film_id = ? AND n = ?", (film_id, n)).fetchone()
        if row is not None:
            takes = [t | said if t["job"] == job_id else t for t in takes_of(row["takes"], old=True)]
            update_scene(conn, film_id, n, takes=json.dumps(takes, ensure_ascii=False))

    async def _best(self, film_id: str, n: int, job: dict[str, Any] | None, shot: list[str]) -> dict[str, Any] | None:
        """(63.1а; DirectorIssues, problem 2) The scene's takes of this shooting (`shot`) are all filmed and the last
        one is not good: the scene keeps the best of them by the look's mark, not the one filmed last - its clip,
        the prompt and the guidance it was filmed from, the look's words on it. Equal marks - the later take, as
        before. The clip the scene has from now on: the next scene goes on from it. `job` - the take filmed last;
        None - it did not come out, and the scene has the one before it back (`_take`)."""

        def choose(conn: sqlite3.Connection) -> str | None:
            row = conn.execute("SELECT job_id, verdict, takes FROM film_scenes WHERE film_id = ? AND n = ?",
                               (film_id, n)).fetchone()  # fmt: skip
            mine = [t for t in takes_of(row["takes"]) if t["job"] in shot]
            if row["verdict"] != "reject" or len(mine) < 2 or row["job_id"] not in shot:
                return row["job_id"]
            best = max(enumerate(mine), key=lambda t: (t[1].get("score") or 0.0, t[0]))[1]
            if best["job"] != row["job_id"] and visual.job(conn, best["job"]) is not None:
                update_scene(conn, film_id, n, job_id=best["job"], prompt=best["prompt"], cfg=best.get("cfg"),
                             verdict=best.get("verdict") or "", reason=best.get("reason") or "",
                             edited=int(bool(best.get("edited"))))  # fmt: skip
                return best["job"]
            return row["job_id"]

        last = job["id"] if job is not None else await self._db.acall(lambda conn: conn.execute(
            "SELECT job_id FROM film_scenes WHERE film_id = ? AND n = ?", (film_id, n)).fetchone()[0])  # fmt: skip
        chosen = await self._db.acall(choose)
        if chosen == last:
            return job
        log.info("film %s, scene %s: the best take is kept, not the last", film_id, n)
        await self._changed(film_id)
        return await self._db.acall(lambda conn: visual.job(conn, chosen)) if job is not None else None

    async def _paid(self, film_id: str, looks: dict[str, Any], tokens: int, cost: float) -> None:
        """What a look's answers used: the film's, and the shooting's looks' (LOOK_USD) - (С4) or what the words on a
        sound used, and the joining's (HEAR_USD)."""
        looks["spent"] += cost
        if tokens or cost:
            await self._db.acall(lambda conn: conn.execute(
                "UPDATE films SET tokens = tokens + ?, cost_usd = round(cost_usd + ?, 6) WHERE id = ?",
                (tokens, cost, film_id)))  # fmt: skip

    async def _shoot(self, found: dict[str, Any], model: dict[str, Any], numbers: list[int]) -> None:
        """The scenes `numbers` filmed in the background, in order (50.7), each looked at (51.3) and its sound heard
        (53.14). (64.5в) A director on this computer and the video model take turns on one card: after every scene the
        one was unloaded and the other loaded - a quarter of a shooting's time, measured. Now it looks at the scenes
        nothing goes on from all together, once they are filmed; those to be filmed anew are filmed together too, and
        looked at again. A scene the next one goes on from is looked at there and then, as before: the next begins with
        its last frame."""
        film_id, error = found["id"], ""
        stop = self._stops[film_id]
        self._keep_card(stop)
        began, spent, filmed = time.monotonic(), 0.0, 0  # (64.5) what the shooting takes besides the filming itself
        # (51.3) the looks of this shooting: scenes filmed anew - as many as there are scenes to film, at most (one
        # scene alone has its own RETAKES)
        retakes = max(RETAKES, len(numbers))
        looks = {"left": retakes, "all": retakes, "spent": 0.0, "off": "", "on": bool(found["checks"]),
                 "missing": 0, "missed": [], "why": "",
                 "only": not found["retakes"]}  # (63.1г) the film's look only marks its scenes  # fmt: skip
        hears = {"spent": 0.0, "off": "", "kept": True}  # (53.14) the words on the scenes' own sound
        tells = self._tells()
        who = found["director"] or await self._db.acall(role_model)
        together = bool(who) and self._judge.local(who)
        modes = {s["n"]: s["mode"] for s in found["scenes"]}
        shot: dict[int, list[str]] = {}  # (63.1а) this shooting's takes of each scene, the scene being at work still

        async def settled(n: int, job: dict[str, Any]) -> None:
            job = await self._best(film_id, n, job, shot.pop(n))
            await self._heard_filmed(found, n, job, hears, stop)

        try:
            going = numbers
            while going and not error and not stop.is_set():
                later: list[tuple[int, dict[str, Any]]] = []  # (64.5в) filmed, and looked at once the rest is
                for n in going:
                    if stop.is_set():
                        break
                    looked = None  # a take filmed anew after a look: the look's own words stay
                    if n not in shot:
                        scene = await self._the_scene(film_id, n)
                        looked = {key: scene[key] for key in ("tries", "verdict", "reason")}  # the take before's (Б3)
                        await self._db.acall(lambda conn, n=n: update_scene(
                            conn, film_id, n, tries=0, verdict="", reason="", proposed=""))  # fmt: skip
                        # (64.0в) its first frame is here now
                        await self._describe(film_id, model, n, tells, stop, kept=True)
                        shot[n] = []
                    waits = together and not (n + 1 in numbers and modes.get(n + 1) in ("continue", "frames"))
                    while True:
                        job, error = await self._take(found, model, n, stop, looked)
                        looked = None
                        if job is not None:
                            shot[n].append(job["id"])
                            spent, filmed = spent + float(job.get("seconds") or 0), filmed + 1
                        if job is None or waits or not looks["on"] or not await self._look(
                                found, model, n, job, looks, stop):  # fmt: skip
                            break
                    if job is None:  # not filmed, or «Стоп»: the next scene would go on from nothing
                        break
                    if waits:
                        later.append((n, job))
                    else:
                        await settled(n, job)
                again = {n for n, job in later if looks["on"] and await self._look(found, model, n, job, looks, stop)}
                for n, job in later:
                    if n not in again:
                        await settled(n, job)
                going = sorted(again)
            for n, takes in shot.items():  # stopped, or not filmed: the best of the takes that did come out
                await self._best(film_id, n, None, takes)
            error = error or looks["off"] or unlooked(looks["missed"], looks["why"]) or undescribed(tells)
            if filmed and not stop.is_set():
                beside, who = (time.monotonic() - began - spent) / filmed, await self._looker(found)
                await self._db.acall(lambda conn: paces.note(conn, f"shoot:{who}", max(0.01, beside)))
        except Exception:
            log.exception("film %s", film_id)
            error = tr("внутренняя ошибка хаба — подробности в журнале")
        finally:
            self._studio.unkeep()
            self._stops.pop(film_id, None)
            self._tasks.pop(film_id, None)
            # («доделки» П10) a scene left «filming» by a failure inside: mended as `start` mends it - it was «not
            # filmed», its take before left in the row and not given back
            await self._db.acall(lambda conn: self._unfilming(conn, film_id))
            await self._changed(film_id, status="ready", error=error, checking=0)

    @one_at_a_time
    async def join(self, film_id: str, *, fade: float | None = None) -> dict[str, Any]:
        """«Собрать ролик» (50.8): the scenes' clips into one MP4 - cut to cut, or with a cross-fade of `fade` seconds
        at each joint (none said: the film's own). Every scene must be filmed, all in one size. The film as it
        begins: ffmpeg works in the background; the file's name is new each time - the window's player may hold the
        one before open."""
        found = await self._film(film_id)
        if not found["scenes"] or any(s["status"] != "done" for s in found["scenes"]):
            raise DirectorError(tr("сначала снимите все сцены: склеивается готовый фильм"), 422)
        fade = float(found["fade"] if fade is None else fade)
        jobs = await self._db.acall(lambda conn: [visual.job(conn, s["job_id"]) for s in found["scenes"]])
        clips = []
        for scene, job in zip(found["scenes"], jobs, strict=True):
            path = self._studio.file(job) if job is not None else None
            if path is None:
                raise DirectorError(tr("клипа сцены {n} уже нет — переснимите её", n=scene["n"]), 404)
            clips.append((path, job["frames"] / job["fps"]))
        if len({(job["width"], job["height"], job["fps"]) for job in jobs}) > 1:
            raise DirectorError(tr("сцены сняты в разном размере — переснимите их одной моделью"), 422)
        # (63.1л; DirectorIssues, problem 7) a scene that goes on begins with the frame the scene before ended on:
        # cut to cut that picture stood for two frames. Each such joint is looked at, and a clip that does begin
        # so is joined without that frame - counted a frame shorter from here on, in the sound's plan too. A
        # cross-fade blends the two frames: nothing to leave out
        skip = set()
        for k in range(1, len(clips)) if fade <= 0 else ():
            if found["scenes"][k]["mode"] in ("continue", "frames") and await self._repeated(jobs[k - 1], clips[k][0]):
                skip.add(k)
                clips[k] = (clips[k][0], clips[k][1] - 1 / jobs[k]["fps"])
        added = await self._added_sound(found, jobs, [seconds for _clip, seconds in clips], fade)
        # «Стоп» of the pieces' making and of ffmpeg's join - («мелочи» С8) of a film with no sound added too: its
        # join of every frame a key frame takes minutes for a long film, and «Стоп» said «это недолго»
        self._stops[film_id] = asyncio.Event()
        if added is not None:
            self._sound.persons()  # (the Studio's audit, Б2) the person's own: the card given away is theirs again
        # (64.1) the models «Авто» has taken for the film's sound: the next join makes it by the same
        kept = {"chosen": self._keeps(found, added["models"])} if added is not None else {}
        began = await self._changed(film_id, status="joining", error="", **kept)
        self._tasks[film_id] = asyncio.create_task(
            self._background(film_id, self._join(film_id, clips, int(jobs[0]["fps"]), fade, added,
                                                 frozenset(skip)))
        )  # fmt: skip
        return began

    async def _repeated(self, before: dict[str, Any], clip: Path) -> bool:
        """(63.1л) Whether a scene's clip begins with the last frame of the scene before once more
        (`ffmpeg.repeats`). What cannot be looked at - that frame is not to be had, ffmpeg did not say - is no
        repeat: the clip is joined whole, as it always was."""
        try:
            end = await self._studio.end_frame(before)
            return bool(await self._studio.ffmpeg_asks(lambda program: ffmpeg.repeats(program, end, clip)))
        except visual.VisualError:
            return False

    async def _added_sound(self, found: dict[str, Any], jobs: list[dict[str, Any]], lengths: list[float],
                           fade: float) -> dict[str, Any] | None:  # fmt: skip
        """What is added to the joined film's sound (53.3, 53.4), or None - nothing: the narrator's lines (the
        scenes that have one, of a film with a voice), the music, and the sounds of the scenes filmed without
        (of a film with sound, when that part is here) - each by its `models` (64.1). Each scene begins where the
        ones before end, less the fades. What cannot be made is refused here, before anything begins."""
        starts = [sum(lengths[:k]) - k * fade for k in range(len(lengths))]
        plan: dict[str, Any] = {"seconds": sum(lengths) - (len(lengths) - 1) * fade, "lines": [], "effects": [],
                                "music": None, "voice": found["voice"],
                                "tempo": float(found.get("voice_tempo") or 1.0),
                                "tone": found["voice_tone"],
                                "tongue": tongue_of(found)}  # fmt: skip
        if found["voice"]:  # (63.2в) each with which reading of it the scene has
            plan["lines"] = [(starts[k], s["say"], int(s.get("say_take") or 0))
                             for k, s in enumerate(found["scenes"]) if s["say"]]  # fmt: skip
        plan["lips"] = await self._speaking(found, jobs, starts, lengths)
        if found["music"] == "made":
            if not found["music_words"]:
                raise DirectorError(tr("напишите, какая музыка нужна фильму: «Звук фильма» → «Музыка»"), 422)
            plan["music"] = found["music_words"]
        elif found["music"] == "file":
            if self.own(found["music_file"]) is None:
                raise DirectorError(tr("файла музыки уже нет — выберите его снова"), 404)
            plan["music"] = self.own(found["music_file"])
        models = {part: await self._makes(found, part) for part in SOUNDS}
        silent = [(starts[k], s, lengths[k]) for k, (s, job) in enumerate(zip(found["scenes"], jobs, strict=True))
                  if s["sound_words"] and not job.get("sound")] if found["sound"] else []  # fmt: skip
        # (64.1) the scenes' sounds go without a word where nothing makes them - not where the person named what does
        for part, needed in (("voice", bool(plan["lines"])), ("music", found["music"] == "made"),
                             ("effects", bool(silent) and bool(found["effects_model"]))):  # fmt: skip
            if needed and not models[part]:
                raise DirectorError(not_here(part, found[f"{part}_model"]), 422)
        if models["effects"]:
            plan["effects"] = silent
        # (53.14) the scenes filmed with sound are heard: (begins, scene, seconds, job)
        plan["own"] = []
        if found["sound"] and await self._sound.ready("listener"):
            plan["own"] = [(starts[k], s, lengths[k], job) for k, (s, job) in enumerate(
                zip(found["scenes"], jobs, strict=True)) if s["sound_words"] and job.get("sound")]  # fmt: skip
        # (63.2ж; DirectorIssues: problem 11, recommendation Х) one sound of the surroundings under the whole film,
        # made by the part that makes the scenes' sounds
        plan["bed"] = found.get("bed_words") or ""
        if plan["bed"] and not models["effects"]:
            raise DirectorError(not_here("effects", found["effects_model"]), 422)
        plan["models"] = {part: models[part] for part, used in (
            ("voice", plan["lines"]), ("music", found["music"] == "made"),
            ("effects", plan["effects"] or plan["bed"] or plan["own"])) if used}  # fmt: skip
        return plan if plan["lines"] or plan["effects"] or plan["music"] or plan["own"] or plan["bed"] else None

    @one_at_a_time
    async def say_again(self, film_id: str, n: int) -> dict[str, Any]:
        """«Озвучить заново» (63.2в; DirectorIssues: problem 17, recommendation Р): scene `n`'s line gets its next
        reading - the same words by the same voice, read by other seeds (`Sound.speak`: `take`) - when the film is
        joined next. The joined file is of the reading before: forgotten; the scene's clip stays. A scene with no
        line, a film with no narrator - there is nothing to read."""
        found = await self._film(film_id)
        scene = next((s for s in found["scenes"] if s["n"] == n), None)
        if scene is None:
            raise DirectorError(tr("нет такой сцены"), 404)
        if not found["voice"] or not scene["say"]:
            raise DirectorError(tr("у сцены нет реплики диктора — озвучивать нечего"), 422)

        def write(conn: sqlite3.Connection) -> None:
            update_scene(conn, film_id, n, say_take=int(scene.get("say_take") or 0) + 1)
            update_film(conn, film_id, file="")

        await self._db.acall(write)
        return await self._changed(film_id)

    async def _length(self, found: dict[str, Any]) -> float:
        """(63.2б) How long the film is as its scenes stand, before it is joined - what its music is made for: a
        scene filmed is as long as its clip, one not filmed yet as its frames at the video model's rate; less the
        film's fades, as it was joined last. The join counts the same way by the clips alone (`_added_sound`)."""
        fps = int((await self.video_model(found))["clip"]["fps"])
        jobs = await self._db.acall(lambda conn: [
            visual.job(conn, s["job_id"]) if s["job_id"] and s["status"] == "done" else None
            for s in found["scenes"]])  # fmt: skip
        lengths = [job["frames"] / job["fps"] if job is not None else scene["frames"] / fps
                   for scene, job in zip(found["scenes"], jobs, strict=True)]  # fmt: skip
        return sum(lengths) - (len(lengths) - 1) * float(found["fade"] or 0.0)

    @one_at_a_time
    async def tune(self, film_id: str) -> tuple[dict[str, Any], str]:
        """«Сделать и послушать» (63.2б; DirectorIssues: problem 16, recommendation П): the film's music by its
        description, made now - before the film is joined, where it could only be heard. (The film, the music's
        file relative to data/media): the piece is there already - named at once; else '' and the film as its
        making begins - in the background, «joining» with `making` "music", stopped by the film's «Стоп»; when it
        is made, `film.tune` {id, file} says so. The piece is the one the join takes (`_pieces`: the same words,
        the same length to a second) - a film whose length changes since has its music made anew then. No made
        music, no words for it, no scenes to tell its length by, the part not here - refused before anything
        begins."""
        found = await self._film(film_id)
        if found["music"] != "made" or not found["music_words"]:
            raise DirectorError(tr("напишите, какая музыка нужна фильму: «Звук фильма» → «Музыка»"), 422)
        if not found["scenes"]:
            raise DirectorError(tr("сначала соберите сценарий — музыка делается на длину ролика"), 422)
        seconds = await self._length(found)
        model = await self._makes(found, "music")
        key = (*music_key(found["music_words"], seconds), *made_by("music", model or sounds_by(found, "music")))
        path = await asyncio.to_thread(self._piece, film_id, "music", *key)
        if await asyncio.to_thread(path.is_file):
            return self.shown(found), path.relative_to(self.media).as_posix()
        if not model:
            raise DirectorError(not_here("music", found["music_model"]), 422)
        self._stops[film_id] = asyncio.Event()
        self._sound.persons()  # the person's own: the card given away is theirs again (Б2)
        self._making[film_id] = "music"
        began = await self._changed(film_id, status="joining", error="", chosen=self._keeps(found, {"music": model}))
        self._tasks[film_id] = asyncio.create_task(self._background(film_id, self._tune(found, path, seconds, model)))
        return began, ""

    async def _tune(self, found: dict[str, Any], path: Path, seconds: float, model: str) -> None:
        """(63.2б) The film's music made into `path`, the card held for it; the film is ready again whatever came
        of it - a failure in its words, «Стоп» without any."""
        film_id, error = found["id"], ""
        stop = self._stops[film_id]

        async def waits(chat: bool) -> None:  # as a join's sound says what it waits for («доделки», after П11)
            (self._waits_chat.add if chat else self._waits_chat.discard)(film_id)
            await self._changed(film_id)

        try:  # (63.2к) its words in English for the engine, asked before the card is taken - as the join asks
            words = await self._english(found, found["music_words"], "music", {"spent": 0.0, "off": ""}, stop)
            async with self._sound.working(stop, waits):
                await self._sound.music(path, stop, words=words, seconds=seconds, model=model)
        except SoundError as exc:
            error = "" if stop.is_set() else str(exc)
        finally:
            self._stops.pop(film_id, None)
            self._making.pop(film_id, None)
            self._waits_chat.discard(film_id)
            await self._changed(film_id, status="ready", error=error)
        if not error and await asyncio.to_thread(path.is_file):
            await self._bus.publish("film.tune", {"id": film_id, "file": path.relative_to(self.media).as_posix()},
                                    persist=False)  # fmt: skip

    async def _speaking(self, found: dict[str, Any], jobs: list[dict[str, Any]], starts: list[float],
                        lengths: list[float]) -> list[tuple[Any, ...]]:  # fmt: skip
        """(57.4) The scenes where the person in the frame says the narrator's line: (the scene's place among the
        clips, its line's among the plan's lines, the scene, its job, where it begins, its length). Such a scene
        with no line, or «Губы под голос» not here - refused before anything begins. A film with no narrator has no
        such scenes (the Studio's audit, Б4): the mark does nothing then, as a line is not read without a voice - it
        refused the join («диктора у фильма нет») while the window hides the marks of a film without a narrator; the
        marks stay for the day a voice is chosen again."""
        speaking = [k for k, s in enumerate(found["scenes"]) if s["speaks"]]
        if not speaking or not found["voice"]:
            return []
        if silent := [found["scenes"][k]["n"] for k in speaking if not found["scenes"][k]["say"]]:
            raise DirectorError(tr("сцена {n} «говорит в кадре», а реплики у неё нет — напишите, что она говорит",
                                   n=silent[0]), 422)  # fmt: skip
        if self._studio.enhance is None or not await self._studio.enhance.ready("lips"):
            raise DirectorError(tr("«{part}» не установлено: «Улучшить ролик» → «Скачать»",
                                   part=tr(enhance.PARTS["lips"]["name"])), 422)  # fmt: skip
        said = [k for k, s in enumerate(found["scenes"]) if s["say"]]  # the order of the plan's lines
        return [(k, said.index(k), found["scenes"][k], jobs[k], starts[k], lengths[k]) for k in speaking]

    async def _lips(self, found: dict[str, Any], plan: dict[str, Any], lines: list[tuple[Path, float]],
                    clips: list[tuple[Path, float]], stop: asyncio.Event) -> list[str]:  # fmt: skip
        """(57.4) The speaking scenes' clips in `clips` in place of their own: each through «Губы под голос», a job
        of the Studio's in turn with the rest - the card is the Studio's for it. Its voice is its line where the
        film says it (`lines`: the narrator's, placed), silence around it, as long as the scene; its sound stays the
        clip's own. One made before from the same clip and the same line is taken again. (63.2г; DirectorIssues:
        problem 37, recommendation З2) What is to be said of them: a line that goes on past its scene - the voice is
        heard in the next one, where no mouth moves to it; the film's last scene is not said here - its line is cut
        with the film (`_pieces`: «диктор не уместился»)."""
        film_id, notes = found["id"], []
        for k, line, scene, job, at, seconds in plan["lips"]:
            if stop.is_set():
                raise SoundError(tr("остановлено"))
            voice, begins = lines[line]
            over = begins + await asyncio.to_thread(seconds_of, voice) - (at + seconds)
            if over > SAY_OVER_S and k != len(clips) - 1:
                notes.append(tr("сцена {n}: реплика длиннее сцены на {over} с — губы остановятся раньше голоса",
                                n=scene["n"], over=decimal(f"{over:.1f}")))  # fmt: skip
            offset = round(max(0.0, begins - at), 3)
            key = hashlib.sha256(repr((job["id"], voice.name, offset, round(seconds, 3))).encode()).hexdigest()[:16]
            kept = scene["lips"]
            made = await self._db.acall(lambda conn, kept=kept: visual.job(conn, kept["job"])) if (
                kept.get("key") == key and kept.get("job")) else None  # fmt: skip
            path = self._studio.file(made) if made is not None and made["status"] == "done" else None
            if path is None:
                made = await self._lipped(found, scene, job, voice, offset, seconds, stop)
                path = self._studio.file(made)
                await self._db.acall(lambda conn, n=scene["n"], made=made, key=key: update_scene(
                    conn, film_id, n, lips=json.dumps({"job": made["id"], "key": key})))  # fmt: skip
                # (63.1и; DirectorIssues, problem 38) the clip with the lips made before is nobody's now: gone at
                # once - it stood in the Studio's list until the cleanup of old pictures came to it
                if kept.get("job") and kept["job"] != made["id"]:
                    with contextlib.suppress(visual.VisualError):  # held by a player, deleted already: the cleanup's
                        await self._studio.remove(kept["job"])
            if path is None:
                raise visual.VisualError(tr("губы сцены {n} не сделаны: {error}", n=scene["n"],
                                            error=tr("видео не собрано")))  # fmt: skip
            clips[k] = (path, clips[k][1])
        return notes

    async def _lipped(self, found: dict[str, Any], scene: dict[str, Any], job: dict[str, Any], voice: Path,
                      offset: float, seconds: float, stop: asyncio.Event) -> dict[str, Any]:  # fmt: skip
        """(57.4) One scene's clip with its lips made to say `voice`, begun `offset` seconds in: the Studio's job,
        waited for - done; «Стоп» stops it."""
        n = scene["n"]
        with tempfile.TemporaryDirectory() as folder:
            track = Path(folder) / "line.wav"
            await self._studio.with_ffmpeg(track, lambda program: ffmpeg.voice_track(
                program, voice, track, seconds=seconds, rate=48000, channels=2, at=offset))  # fmt: skip
            try:  # the voice's file is copied beside the job: this one may go
                began = await self._studio.improve({"from_job": job["id"], "lips": {
                    "voice": "file", "path": str(track), "own": True}}, "film")  # fmt: skip
            except visual.VisualError as exc:
                raise visual.VisualError(tr("губы сцены {n} не сделаны: {error}", n=n, error=exc), exc.status) from None
        await self._bus.publish("film.progress", {"id": found["id"], "scene": n, "job": began["id"], "lips": True},
                                persist=False)  # fmt: skip
        done = await self._studio.until_done(began["id"], stop)
        if stop.is_set():
            raise SoundError(tr("остановлено"))
        if done is None or done["status"] != "done":
            raise visual.VisualError(tr("губы сцены {n} не сделаны: {error}", n=n,
                                        error=(done or {}).get("error") or tr("видео не собрано")))  # fmt: skip
        return done

    def _piece(self, film_id: str, kind: str, *key: Any) -> Path:
        """Where a piece of the film's added sound lies - made before by the same words, or to be made (blocking):
        film-<id>-<kind>-<what it is made from, hashed>.wav."""
        name = f"film-{film_id}-{kind}-{hashlib.sha256(repr(key).encode()).hexdigest()[:10]}.wav"
        made = next(iter(self.media.glob(f"*/{name}")), None)
        return made or self.media / f"{datetime.now(UTC):%Y-%m}" / name

    async def _hurried(self, film_id: str, voice: Path, tempo: float) -> Path:
        """(64.11) A line's reading `tempo` times as fast and (64.11б) with no pause longer than SAY_PAUSE_S between its
        words, in a file of its own: the reading itself is kept - a film made longer has it at its own pace again."""
        path = self._piece(film_id, "say", voice.name, tempo, SAY_PAUSE_S)
        if not await asyncio.to_thread(path.is_file):
            await self._studio.with_ffmpeg(path, lambda program: ffmpeg.paced(program, voice, path, tempo, SAY_PAUSE_S))
        return path

    async def _pieces(self, found: dict[str, Any], plan: dict[str, Any], stop: asyncio.Event) -> dict[str, Any]:
        """The plan's pieces as files (53.3, 53.4): {lines: [(file, at)], effects: [(file, at, seconds)], music,
        note}. The ones not made yet are made now, the card held for all of them in a row. A line begins with its
        scene, and after the line before has ended; one that runs past the film's end is said (`note`). A scene's
        sound is heard once made (53.13, `_takes`): one that is not right is made again."""
        film_id, seconds, todo = found["id"], plan["seconds"], []
        models = {part: plan["models"].get(part) or sounds_by(found, part) for part in SOUNDS}  # (64.1)

        def place(kind: str, make: Callable[[Path], Awaitable[Path]], *key: Any, first: Ask | None = None) -> Path:
            """`first` (64.5а) - what the engine of sound is asked for it first: made ahead with the others."""
            path = self._piece(film_id, kind, *key)
            # («мелочи» С6) one line of two scenes is one file: made once, not twice into one place
            if not path.is_file() and all(path != made for made, *_rest in todo):
                todo.append((path, make, first))
            return path

        tempo, tone = float(plan.get("tempo") or 1.0), plan.get("tone") or ""
        unclear: dict[Path, str] = {}  # (64.10) the lines read now: what was heard of one not clear, '' of a clear one

        def read(text: str, take: int) -> Callable[[Path], Awaitable[Path]]:
            """What reads a line into its file. (63.2в) `take` - which reading of it this is; a narrator of another
            pace than the voice's own has the line read as the voice reads and brought to the pace by ffmpeg - its
            pitch stays, its length changes: everything after goes by the file's own length."""

            async def make(path: Path) -> Path:
                told = lambda heard: unclear.__setitem__(path, heard)  # noqa: E731
                if tempo == 1.0:
                    return await self._sound.speak(path, stop, text=text, voice=plan["voice"], take=take,
                                                   model=models["voice"], tone=tone, tongue=plan.get("tongue") or "",
                                                   told=told)  # fmt: skip
                own = path.with_name(f"{path.stem}.read{path.suffix}")
                try:
                    await self._sound.speak(own, stop, text=text, voice=plan["voice"], take=take,
                                            model=models["voice"], tone=tone, tongue=plan.get("tongue") or "",
                                            told=told)  # fmt: skip
                    await self._studio.with_ffmpeg(path, lambda program: ffmpeg.paced(program, own, path, tempo))
                finally:
                    with contextlib.suppress(OSError):
                        await asyncio.to_thread(own.unlink, True)
                return path

            return make

        said = [(place("say", read(text, take), *line_key(plan["voice"], text, take, tempo, models["voice"], tone,
                                                          plan.get("tongue") or ""),
                       first=self._sound.line(text=text, voice=plan["voice"], take=take, model=models["voice"],
                                              tone=tone, tongue=plan.get("tongue") or "")), at)
                for at, text, take in plan["lines"]]  # fmt: skip
        sounds = [{"scene": scene, "at": at, "seconds": length, "takes": [],
                   # (63.2д) made in place of the scene's own sound, which was not right (`_own`): the better of
                   # the two is the film's (`_replaced`) - such a one is never left out as wrong by itself
                   "own": scene["n"] in (plan.get("amiss") or ()),
                   "path": self._piece(film_id, "fx", *sound_key(scene, length, models["effects"]))}
                  for at, scene, length in plan["effects"]]  # fmt: skip
        # (63.2к) the joining's questions to the director's model about its sounds - whether one fits, what a
        # description is in English: one purse (HEAR_USD), one «it does not answer»
        hears: dict[str, Any] = {"spent": 0.0, "off": ""}
        english: dict[str, str] = {}

        async def worded(text: str, kind: str) -> str:
            """(63.2к) A description as the engine of sound is given it - in English: asked once a joining, and only
            of a piece that is to be made now. The piece stays named by the person's own words."""
            if text not in english:
                english[text] = await self._english(found, text, kind, hears, stop)
            return english[text]

        music = plan["music"]
        if isinstance(music, str):
            key = (*music_key(plan["music"], seconds), *made_by("music", models["music"]))
            tune = music if self._piece(film_id, "music", *key).is_file() else await worded(music, "music")
            music = place("music", lambda p: self._sound.music(p, stop, words=tune, seconds=seconds,
                                                               model=models["music"]), *key)  # fmt: skip
        makers = await self._makers(found, models["effects"])
        bed = None  # (63.2ж) the surroundings' sound, as long as the film: named by its words and that length
        if plan.get("bed"):
            key = (plan["bed"], round(seconds), *made_by("effects", models["effects"]))
            air = plan["bed"] if self._piece(film_id, "bed", *key).is_file() else await worded(plan["bed"], "sound")
            bed = place("bed", lambda p: self._bed(p, stop, words=air, seconds=seconds, makers=makers), *key,
                        first=self._sound.noise(words=air, seconds=min(seconds, audio_cpp.EFFECT_S[1]),
                                                model=makers[0]))  # fmt: skip
        await self._takes(found, sounds, todo, stop, hears, worded, makers=makers)
        note, longs = "", [await asyncio.to_thread(seconds_of, path) for path, _at in said]
        saying = [s for s in found["scenes"] if s["say"]]  # the order of the plan's lines
        fixed = {k for k, s in enumerate(saying) if s["speaks"]}
        begins, over = laid([at for _path, at in said], longs, seconds, fixed)
        voices = [path for path, _at in said]
        if over > SAY_CUT_S:
            # (64.11; DirectorIssues, problem 286) the film would cut the last words: «centonovanta rubli» was heard
            # as «cento». All the lines a little faster, no more than it takes: one pace for the whole film. (64.11б)
            # Not enough - as early as the line before lets them besides: better a price before its scene than none
            for early, hurry in itertools.product((SAY_EARLY_S, seconds), HURRY):
                begins, over = laid([at for _path, at in said], [long / hurry for long in longs], seconds, fixed, early)
                if over <= SAY_CUT_S:
                    break
            voices = [await self._hurried(film_id, path, hurry) for path in voices]
            longs = [await asyncio.to_thread(seconds_of, path) for path in voices]
            begins, over = laid([at for _path, at in said], longs, seconds, fixed, early)
        lines = list(zip(voices, begins, strict=True))
        # (63.2з) each line as it is said: when it begins, how long its reading is, its words
        spoken = [(at, long, text) for at, long, (_at, text, _take) in zip(begins, longs, plan["lines"], strict=True)]
        if over > SAY_CUT_S:
            note = tr("диктор не уместился в фильм на {over} с — сократите его текст", over=f"{over:.1f}")
        # (64.10) a line whose every reading had a word spoilt: the person is to hear it. Kept with its scene, by its
        # file: the next joining makes it no more, and says so still
        doubtful = []
        for (path, _at), scene in zip(said, saying, strict=True):
            was = scene["heard"].get("said") or {}
            if path in unclear and (now := {"file": path.name, "heard": unclear[path]} if unclear[path] else {}) != was:
                await self._keep_heard(film_id, scene["n"], said=now)
                was = now
            if was.get("file") == path.name:
                doubtful.append(tr("проверьте на слух реплику «{line}»: программе послышалось «{heard}» — «Озвучить "
                                   "заново» у сцены или напишите её другими словами", line=scene["say"],
                                   heard=was["heard"]))  # fmt: skip
        note = "; ".join(filter(None, [note, *doubtful]))
        # (63.2д) a made sound the director's model called wrong take after take is not the film's (`_takes`: `out`);
        # its file is kept all the same (`kept`)
        mixed = [fx for fx in sounds if not fx["out"]]
        return {"lines": lines, "effects": [(fx["path"], fx["at"], fx["seconds"]) for fx in mixed], "music": music,
                "note": note, "kept": [*(fx["path"] for fx in sounds), *(path for path, _at in said)],
                "spoken": spoken, "bed": bed}  # fmt: skip

    async def _makers(self, found: dict[str, Any], model: str) -> list[str]:
        """(64.2) Which model makes each take of a scene's sound: `model` - and where the person has named none and
        another is on this computer, that one the last: two takes of one model that came out a hum or «не то» say more
        of the model than of the seed."""
        others = [] if found["effects_model"] else [m for m in await self._sound.here("effects") if m != model]
        return [model] * (FX_TAKES - 1) + (others[:1] or [model])

    async def _bed(self, path: Path, stop: asyncio.Event, *, words: str, seconds: float,
                   makers: list[str]) -> Path:  # fmt: skip
        """(63.2ж) The sound of the film's surroundings into `path`, as long as the film. Inside `Sound.working`.
        The model makes EFFECT_S at most at once: a longer film has the piece go round, cross-faded (`ffmpeg.looped`).
        With the listener here a take is measured as a scene's sound is - what it is named, where its energy lies
        (`hearing.fault`) - and one that came out as a hum or as silence is made again, FX_TAKES at most (64.3: not by
        the model that made HUMS hums of it), the first without a fault kept; no model is asked: under a whole film any
        sound of the place fits. `makers` - the model of each take (`_makers`)."""
        long = min(seconds, audio_cpp.EFFECT_S[1])
        listens = await self._sound.ready("listener")
        takes: list[tuple[bool, int, Path]] = []
        hums: list[str] = []  # the models whose takes were hums
        try:
            for n in range(FX_TAKES if listens else 1):
                if hums.count(makers[n]) >= HUMS:
                    break
                if stop.is_set():
                    raise SoundError(tr("остановлено"))
                take = path.with_name(f"{path.stem}.take{n}{path.suffix}")
                await self._sound.effect(take, stop, words=words, seconds=long, take=n, model=makers[n])
                amiss = False
                if listens:
                    said = await self._measured(take, stop)
                    amiss = said is not None and bool(hearing.fault(*said, asked=words))
                    hums += [makers[n]] if said is not None and hearing.hums(*said, asked=words) else []
                takes.append((amiss, n, take))
                if not amiss:
                    break
            best = min(takes)[2]
            if seconds > long + 0.5:
                await self._studio.with_ffmpeg(
                    path, lambda program: ffmpeg.looped(program, best, path, seconds=seconds))  # fmt: skip
            else:
                await asyncio.to_thread(os.replace, best, path)
        finally:
            for _amiss, _n, take in takes:
                with contextlib.suppress(OSError):
                    await asyncio.to_thread(take.unlink, True)
        return path

    async def _own_heard(self, found: dict[str, Any], scene: dict[str, Any], job: dict[str, Any],
                         hears: dict[str, Any], stop: asyncio.Event) -> dict[str, Any] | None:  # fmt: skip
        """What is heard in the sound the video model filmed with a scene (53.14): {job, heard, bad, mark} - kept
        with the scene, and not heard twice for one clip. None - nothing is known: no clip, no sound in it, the
        listener did not say."""
        kept = scene["heard"].get("own") or {}
        if kept.get("job") == job["id"]:
            return kept
        clip = self._studio.file(job)
        if clip is None:
            return None
        with tempfile.TemporaryDirectory() as folder:
            wav = Path(folder) / "own.wav"
            try:
                await self._studio.with_ffmpeg(wav, lambda program: ffmpeg.sound_of(program, clip, wav))
            except visual.VisualError:
                return None
            said = await self._verdict(found, scene, wav, hears, stop)
        if said is None:
            return None
        own = {"job": job["id"], "heard": said["heard"], "bad": said["bad"], "mark": said["mark"]}
        await self._keep_heard(found["id"], scene["n"], own=own)
        return own

    async def _heard_filmed(self, found: dict[str, Any], n: int, job: dict[str, Any], hears: dict[str, Any],
                            stop: asyncio.Event) -> None:  # fmt: skip
        """A scene just filmed with sound is heard (53.14): its card says what sounds in it before the film is
        joined. It stops no shooting: what is not heard now is heard when the film is joined."""
        if not found["sound"] or not job.get("sound") or stop.is_set() or not await self._sound.ready("listener"):
            return
        scene = await self._the_scene(found["id"], n)
        if scene["sound_words"]:
            with contextlib.suppress(SoundError):
                await self._own_heard(found, scene, job, hears, stop)

    async def _own(self, found: dict[str, Any], plan: dict[str, Any], stop: asyncio.Event) -> dict[int, float]:
        """The scenes' own sound heard, each scene's (53.14; the user's word: «заменять самому»): for one that is
        not right the engine of sound makes the scene's sound - it joins the plan's `effects`, when that part is
        here. Such scenes: {n: the mark of its own sound}."""
        hears, amiss = {"spent": 0.0, "off": ""}, {}
        makes = bool(plan["own"]) and bool(plan["models"].get("effects"))
        for at, scene, seconds, job in plan["own"]:
            if stop.is_set():
                raise SoundError(tr("остановлено"))
            own = await self._own_heard(found, scene, job, hears, stop)
            if own is not None and own["bad"] and makes:
                plan["effects"].append((at, scene, seconds))
                amiss[scene["n"]] = own.get("mark", 0)
        return amiss

    async def _replaced(self, film_id: str, plan: dict[str, Any], made: dict[str, Any],
                        amiss: dict[int, float]) -> list[tuple[float, float]]:  # fmt: skip
        """Which scenes' own sound gives way to the made one (53.14): where the made sound came out better than
        the scene's own. The stretches of the film to be silenced (begins, seconds); a made sound that is no
        better is left out of the mix (`made["effects"]`) - the scene keeps its own. Said with each scene."""
        now = (await self._db.acall(lambda conn: film(conn, film_id)))["scenes"]
        mute, out = [], set()
        for at, scene, seconds in plan["effects"]:
            if (n := scene["n"]) not in amiss:
                continue
            heard = next(s for s in now if s["n"] == n)["heard"]
            better = heard.get("made", {}).get("mark", -1) > amiss[n]
            if better:
                mute.append((at, seconds))
            else:
                out.add(at)
            await self._keep_heard(film_id, n, own=heard.get("own", {}) | {"replaced": better})
        made["effects"] = [fx for fx in made["effects"] if fx[1] not in out]
        return mute

    async def _english(self, found: dict[str, Any], text: str, kind: str, hears: dict[str, Any],
                       stop: asyncio.Event) -> str:  # fmt: skip
        """(63.2к; DirectorIssues: problem 44, recommendation П2) A description of music or of a sound (`kind`) as
        the engine of sound is given it. The models of sound were taught on English, and a description written in
        Russian went to them as it was: now the director's model - the film's, else the role's - puts it into
        English first (`hearing.english_question`). Asked as a sound's fitness is asked (`_fits`): of the joining's
        purse, a model on this computer thinking less, «Выгрузить» stopping the film. The words as they are - when
        they are English already by their letters, there is no model, the purse is spent, or it does not answer:
        the film is made all the same, as before; a model that did not answer in time is not asked again in this
        joining."""
        if not hearing.foreign(text) or hears["off"] or stop.is_set():
            return text
        chosen = found["director"] or await self._db.acall(role_model)
        if not chosen or hears["spent"] >= HEAR_USD:
            return text
        system, prompt, form = hearing.english_question(text, kind)
        local = self._judge.local(chosen)
        asking = self._studio.asking(stop.set) if local else contextlib.nullcontext()
        shorter = {"effort": LOOK_EFFORT, "max_tokens": LOOK_TOKENS} if local else {}
        try:
            with asking:
                said = await self._judge.complete(
                    chosen, system, prompt, hearing.english_reader(visual.SOUND_WORDS), conversation_id=None,
                    meta={"purpose": "director", "film_id": found["id"]}, form=form, timeout_s=HEAR_TIMEOUT_S,
                    cancel=stop, **shorter)  # fmt: skip
        except JudgeError as exc:
            await self._paid(found["id"], hears, exc.tokens, exc.cost_usd)
            if exc.kind != "form":  # it did not answer at all: the rest of this joining goes without it
                hears["off"] = str(exc)
            log.warning("film %s: a description goes to the engine of sound as it is written: %s", found["id"], exc)
            return text
        await self._paid(found["id"], hears, said["tokens"], said["cost_usd"])
        return said["english"]

    async def _takes(self, found: dict[str, Any], sounds: list[dict[str, Any]],
                     todo: list[tuple[Path, Callable[[Path], Awaitable[Path]], Ask | None]], stop: asyncio.Event,
                     hears: dict[str, Any], worded: Callable[[str, str], Awaitable[str]], *,
                     makers: list[str]) -> None:  # fmt: skip
        """The pieces to be made (`todo`) and the scenes' sounds (`sounds`: scene, seconds, path) - made, the card
        held for all of a round in a row. (53.13) With the listener here a scene's sound is heard once made: what
        sounds in it, where its energy lies, whether that is what the scene asks for (`_verdict`). One that is not
        right is made again by the next seed - FX_TAKES takes at most - and the best take is the scene's; what was
        heard is kept with the scene. A sound made before and not heard yet is heard as the first take. The
        director's model is asked between the rounds, the card given: its answer may come from the card. (64.2)
        `makers` - the model of each take (`_makers`): the scene says when its sound is another's (`by`), and such a
        one is made anew once the person has named the model themselves."""
        film_id = found["id"]
        listens = bool(sounds) and await self._sound.ready("listener")

        def take(fx: dict[str, Any], n: int) -> Path:
            return fx["path"].with_name(f"{fx['path'].stem}.take{n}{fx['path'].suffix}")

        def unheard(fx: dict[str, Any]) -> bool:
            return listens and fx["scene"]["heard"].get("made", {}).get("file") != fx["path"].name

        for fx in sounds:
            if other_made(fx["scene"], found["effects_model"]) and not unheard(fx) and fx["path"].is_file():
                await asyncio.to_thread(fx["path"].unlink, True)
        going = [fx for fx in sounds if not fx["path"].is_file() or unheard(fx)]
        for fx in sounds:  # (63.2д) a sound heard before and left out of the film then is left out now
            fx["out"] = fx not in going and not fx.get("own") and bool(
                fx["scene"]["heard"].get("made", {}).get("out"))  # fmt: skip

        async def waits(chat: bool) -> None:  # («доделки», after П11) the window says what the film's sound waits for
            (self._waits_chat.add if chat else self._waits_chat.discard)(film_id)
            await self._changed(film_id)

        try:
            for fx in going:  # a sound made before, not heard yet: its first take
                if fx["path"].is_file():
                    await asyncio.to_thread(os.replace, fx["path"], take(fx, 0))
            for n in range(FX_TAKES if listens else 1):
                making = [fx for fx in going if not take(fx, n).is_file()]
                for fx in making:  # (63.2к) in English for the engine - asked before the card is taken
                    fx["words"] = await worded(fx["scene"]["sound_words"], "sound")
                if making or todo:
                    firsts = [first for _path, _make, first in todo if first is not None]
                    firsts += [self._sound.noise(words=fx["words"], seconds=fx["seconds"], take=n, model=makers[n])
                               for fx in making]  # fmt: skip
                    async with self._sound.working(stop, waits), self._sound.ahead(firsts, stop):
                        for path, make, _first in todo:
                            if stop.is_set():
                                raise SoundError(tr("остановлено"))
                            await make(path)
                        todo = []
                        for fx in making:
                            if stop.is_set():
                                raise SoundError(tr("остановлено"))
                            await self._sound.effect(take(fx, n), stop, words=fx["words"],
                                                     seconds=fx["seconds"], take=n, model=makers[n])  # fmt: skip
                again = []
                for fx in going:
                    said = (await self._verdict(found, fx["scene"], take(fx, n), hears, stop, made=True)
                            if listens else None)  # fmt: skip
                    fx["takes"].append((said, take(fx, n), makers[n]))
                    if said is not None and said["bad"]:
                        # (64.3) a hum twice by one model: the third take would be a hum too - unless another makes it
                        hums = sum(bool(s and s["hum"]) for s, _path, by in fx["takes"] if by == makers[-1])
                        if hums < HUMS:
                            again.append(fx)
                going = again
                if not going:
                    break
            for fx in sounds:
                if not fx["takes"]:
                    continue
                said, best, by = max(fx["takes"], key=lambda t: t[0]["mark"] if t[0] else -1)
                await asyncio.to_thread(os.replace, best, fx["path"])
                if said is not None:
                    made = {"file": fx["path"].name, "heard": said["heard"], "bad": said["bad"],
                            "mark": said["mark"], "takes": len(fx["takes"])}  # fmt: skip
                    if by != makers[0]:
                        made["by"] = by
                    # (63.2д; DirectorIssues: problem 24, recommendation Щ) the best take is one the director's
                    # model called wrong - so were they all: no made sound is better than music where wind was
                    # asked for. The take stays on the disk, heard: the next join neither makes nor asks again
                    # (64.10) ...and a crackle, whatever crackles, is worse than no sound
                    if (said["mark"] < hearing.FITS or said["crackle"]) and not fx.get("own"):
                        made["out"] = fx["out"] = True
                    await self._keep_heard(film_id, fx["scene"]["n"], made=made)
        finally:
            for fx in sounds:  # «Стоп», or a failure: a take made is not lost, the others are not left
                left = [path for path in (take(fx, n) for n in range(FX_TAKES)) if path.is_file()]
                if left and not fx["path"].is_file():
                    await asyncio.to_thread(os.replace, left.pop(0), fx["path"])
                for path in left:
                    with contextlib.suppress(OSError):
                        await asyncio.to_thread(path.unlink, True)

    async def _keep_heard(self, film_id: str, n: int, **said: Any) -> None:
        """What was heard in a scene's sound, kept with the scene: `own` - the video model's, `made` - the engine's."""

        def write(conn: sqlite3.Connection) -> None:
            row = conn.execute("SELECT heard FROM film_scenes WHERE film_id = ? AND n = ?", (film_id, n)).fetchone()
            if row is not None:
                update_scene(conn, film_id, n, heard=json.dumps(heard_of(row["heard"]) | said, ensure_ascii=False))

        await self._db.acall(write)
        await self._changed(film_id)

    async def _measured(self, sound: Path, stop: asyncio.Event, *,
                        made: bool = True) -> tuple[hearing.Labels, dict[str, float] | None] | None:  # fmt: skip
        """What the listener names in a sound and where its energy lies; None - it did not say. (64.3) A `made` sound is
        heard as the film has it (`ffmpeg.as_mixed`) - without the rumble the film cuts away; the video model's own
        sound goes into the film as it is."""
        try:
            with tempfile.TemporaryDirectory() as folder:
                hears = sound
                if made:
                    hears = Path(folder) / "mixed.wav"
                    await self._studio.with_ffmpeg(hears, lambda program: ffmpeg.as_mixed(program, sound, hears))
                labels = await self._sound.listen(hears, stop)
                bands = await self._studio.ffmpeg_asks(lambda program: ffmpeg.bands(program, hears))
                if bands is not None:  # (64.10)
                    bands["crackle"] = await self._studio.ffmpeg_asks(lambda program: ffmpeg.crackle(program, hears))
                lost = made and bands is not None and bands["level"] < ffmpeg.LOST_DB
                return labels, None if lost else bands
        except (SoundError, visual.VisualError) as exc:
            if stop.is_set():
                raise SoundError(tr("остановлено")) from None
            log.warning("a sound is not heard: %s", exc)
            return None

    async def _verdict(self, found: dict[str, Any], scene: dict[str, Any], sound: Path, hears: dict[str, Any],
                       stop: asyncio.Event, *, made: bool = False) -> dict[str, Any] | None:  # fmt: skip
        """What is heard in a sound of the scene and whether it is right (53.13; hub/hearing.py): {heard, bad,
        mark}. The listener names what sounds, ffmpeg measures where its energy lies, the director's model says
        whether that is what the scene asks for (`_fits`). `made` - by the engine of sound, not filmed. None - the
        listener did not say: nothing is known of the sound, and it stays as it is."""
        if (measured := await self._measured(sound, stop, made=made)) is None:
            return None
        self._heard += 1
        return hearing.verdict(*measured, await self._fits(found, scene, measured[0], hears, stop),
                               asked=scene.get("sound_words") or "")  # fmt: skip

    async def _fits(self, found: dict[str, Any], scene: dict[str, Any], labels: list[tuple[str, float]],
                    hears: dict[str, Any], stop: asyncio.Event) -> dict[str, Any] | None:  # fmt: skip
        """The director's model's word on a scene's sound (53.13): {fits, heard, why}; None - it is not asked (no
        model for the role, the joining's money for it spent) or did not answer - then the sound is judged by its
        measure alone, and no other sound of this joining is asked about (`hears`: spent, off). (С4) A director on
        this computer is asked as the look asks it (М4): it thinks less, within LOOK_TOKENS; a sound it said nothing
        of in time, or not in the form asked, is this one judged by its measure alone - the next one is asked;
        LOOK_MISSES such in a row (`missing`) - no other."""
        if hears["off"] or stop.is_set():
            return None
        chosen = found["director"] or await self._db.acall(role_model)
        if not chosen or hears["spent"] >= HEAR_USD:
            hears["off"] = "no model" if not chosen else "spent"
            return None
        system, prompt, form = hearing.question(scene, labels)
        local, kept = self._judge.local(chosen), bool(hears.get("kept"))
        if local and kept:  # the film is shot, the card kept for it: let go for the answer, as for a look (51.3)
            self._studio.lend(stop.set)
        # («мелочи» С3) a film being joined: «Выгрузить» while its director here answers stops it - the question, the
        # person's, would take the card back at its gate
        asking = self._studio.asking(stop.set) if local and not kept else contextlib.nullcontext()
        shorter = {"effort": LOOK_EFFORT, "max_tokens": LOOK_TOKENS} if local else {}  # (С4) a cloud's: as was
        try:
            with asking:
                said = await self._judge.complete(
                    chosen, system, prompt, hearing.reader(), conversation_id=None,
                    meta={"purpose": "director", "film_id": found["id"], "scene": scene["n"]}, form=form,
                    timeout_s=HEAR_TIMEOUT_S, cancel=stop, **shorter)  # fmt: skip
        except JudgeError as exc:
            await self._paid(found["id"], hears, exc.tokens, exc.cost_usd)  # (С4) the answers not in the form asked
            hears["missing"] = hears.get("missing", 0) + 1
            if exc.kind in ("timeout", "form") and hears["missing"] < LOOK_MISSES and not stop.is_set():
                log.warning("film %s, scene %s: its sound is judged by its measure alone: %s", found["id"],
                            scene["n"], exc)  # fmt: skip
            else:
                hears["off"] = str(exc)
                log.warning("film %s: the sounds are judged by their measure alone: %s", found["id"], exc)
            return None
        finally:
            if local and kept:
                self._keep_card(stop)
        hears["missing"] = 0
        await self._paid(found["id"], hears, said["tokens"], said["cost_usd"])
        return said

    async def _join(self, film_id: str, clips: list[tuple[Path, float]], fps: int, fade: float,
                    added: dict[str, Any] | None = None, skip: frozenset[int] = frozenset()) -> None:  # fmt: skip
        """The film joined in the background (`join`). (63.1л) `skip` - the scenes, by their place, whose clip begins
        with the last frame of the scene before once more: joined without that frame."""
        name = f"{datetime.now(UTC):%Y-%m}/film-{film_id}-{uuid.uuid4().hex[:6]}.mp4"
        target, note = self.media / name, ""
        cut = target.with_name(target.stem + ".cut.mp4") if added else target  # the scenes joined, before the mix
        clips, made = list(clips), None
        said: list[str] = []  # (63.2г) what the join says of the film besides its sound's own note
        mixed = target  # (63.2з) the film with its sound mixed, before its subtitles are drawn: beside, then
        began, worked, heard = time.monotonic(), self._sound.worked, self._heard  # (64.5)
        try:
            await asyncio.to_thread(target.parent.mkdir, parents=True, exist_ok=True)
            if added:  # the pieces first: (57.4) a speaking scene's lips go where its line is said
                stop = self._stops[film_id]
                found = await self._db.acall(lambda conn: film(conn, film_id))
                amiss = await self._own(found, added, stop)
                added["amiss"] = set(amiss)
                if added["lines"] or added["effects"] or added["music"] or added["bed"]:
                    made = await self._pieces(found, added, stop)
                if added["lips"] and made is not None:
                    said += await self._lips(found, added, made["lines"], clips, stop)
            stop = self._stops.get(film_id)  # the film's «Стоп» (С8: with nothing added too)
            await self._made(cut, stop, lambda program, halt: ffmpeg.join(program, clips, cut, fps=fps, fade_s=fade,
                                                                          skip=skip, cancel=halt))  # fmt: skip
            if stop is not None and stop.is_set():  # «Стоп» as the join ended
                raise SoundError(tr("остановлено"))
            if added and made is not None:
                note = "; ".join(filter(None, [made["note"], *said]))
                used = {p for p, *_ in (*made["lines"], *made["effects"])} | {made["music"], made["bed"]} | set(
                    made["kept"])  # fmt: skip
                mute = await self._replaced(film_id, added, made, amiss)
                # (63.2з; DirectorIssues: recommendation Ф) the narrator's lines as subtitles: the film is mixed
                # beside first (`mixed`), then its picture is coded anew with them drawn in
                cues = ffmpeg.captions(made["spoken"], added["seconds"]) if found["subtitles"] else []
                if cues:
                    mixed = target.with_name(target.stem + ".mix.mp4")
                if made["lines"] or made["effects"] or made["music"] or made["bed"] or mute:
                    await self._made(mixed, stop, lambda program, halt: ffmpeg.dub(
                        program, cut, mixed, seconds=added["seconds"], lines=made["lines"], music=made["music"],
                        effects=made["effects"], own_music=isinstance(added["music"], Path), mute=mute,
                        music_db=found["music_db"], effects_db=found["effects_db"], ambience=made["bed"],
                        cancel=halt))  # fmt: skip
                else:  # (63.2д) the one sound made was left out: nothing is added, the film as it was joined
                    await asyncio.to_thread(os.replace, cut, mixed)
                if cues:
                    await self._made(target, stop, lambda program, halt: ffmpeg.captioned(
                        program, mixed, target, cues, cancel=halt))  # fmt: skip
                await asyncio.to_thread(self._unlink_pieces, film_id, used)
            elif added:  # the scenes' own sound was heard, and nothing is to be added: the film as it was joined
                await asyncio.to_thread(os.replace, cut, target)
            if made is None:  # («мелочи» С5) nothing added: the pieces made for its sound before are nobody's now
                await asyncio.to_thread(self._unlink_pieces, film_id, set())
        except (visual.VisualError, SoundError) as exc:
            stopped = (stop := self._stops.get(film_id)) is not None and stop.is_set()
            await self._changed(film_id, status="ready", error="" if stopped else str(exc))
            raise DirectorError(str(exc), exc.status) from None
        finally:
            self._stops.pop(film_id, None)
            for beside in {cut, mixed} - {target}:
                with contextlib.suppress(OSError):
                    await asyncio.to_thread(beside.unlink, True)
        rest = time.monotonic() - began - (self._sound.worked - worked)  # (64.5) what it took besides its pieces
        # (64.9) a joining that heard no scene takes seconds, one that heard three - a minute and more: told apart
        what = "join+lips" if added and added["lips"] else "join+heard" if self._heard > heard else "join"
        await self._db.acall(lambda conn: paces.note(conn, what, max(0.01, rest)))
        # the ones joined before - not the film's improved videos, nor the joined video one of them is being made
        # from: the mask is theirs too (the Studio's audit, А3)
        spare = await self._db.acall(lambda conn: improved(conn, film_id))
        await asyncio.to_thread(self._unlink, film_id, "*.mp4", target, spare)
        # (63.1к) what the film is to be improved by, by itself: a job of the Studio's begun once the joined video is
        # the film's - before the film is told ready, so that it is ready with that job among its own. One that does
        # not begin - its part deleted since it was chosen - is the film's word: the film is joined all the same

        def kept(conn: sqlite3.Connection) -> dict[str, Any]:
            update_film(conn, film_id, file=name, fade=fade)
            return heard_of(conn.execute("SELECT after FROM films WHERE id = ?", (film_id,)).fetchone()[0])

        if after := await self._db.acall(kept):
            try:
                await self._studio.improve({"film": film_id, **after}, "film")
            except visual.VisualError as exc:
                missed = tr("улучшение после сборки не начато: {error}", error=exc)
                note = f"{note}; {missed}" if note else missed
        await self._changed(film_id, status="ready", file=name, fade=fade, error=note)

    async def _made(self, target: Path, stop: asyncio.Event | None,
                    make: Callable[[Path, threading.Event], None]) -> None:  # fmt: skip
        """A file of the film's made by ffmpeg (`make(program, halt)`, blocking; `Visual.with_ffmpeg`). `stop` - the
        film's «Стоп» (the Studio's audit, Б6): it kills ffmpeg - the join and the mix did not look at it, and the
        film came out joined after «Стоп». The work is waited for all the same: it holds the Studio's ffmpeg."""
        halt = threading.Event()
        going = asyncio.ensure_future(self._studio.with_ffmpeg(target, lambda program: make(program, halt)))
        waiting = asyncio.ensure_future(stop.wait()) if stop is not None else None
        try:
            await asyncio.wait({going} | ({waiting} if waiting is not None else set()),
                               return_when=asyncio.FIRST_COMPLETED)  # fmt: skip
        finally:
            if waiting is not None:
                waiting.cancel()
            if not going.done():
                halt.set()  # «Стоп», or the hub closes
        await going

    def _unlink_pieces(self, film_id: str, used: set[Path | None]) -> None:
        """The pieces of the film's added sound that the film as it is now does not use (blocking)."""
        for kind in ("say", "fx", "music", "bed"):
            for path in self.media.glob(f"*/film-{film_id}-{kind}-*.wav"):
                if path not in used:
                    with contextlib.suppress(OSError):
                        path.unlink()
